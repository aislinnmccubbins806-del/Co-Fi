//! Windows-only HTTPS, SHA256, random state and per-user credential protection.
use std::{ffi::c_void, io::Read, ptr::{null,null_mut}, time::{Duration,Instant}};
type Handle=*mut c_void;
#[link(name="bcrypt")]
extern "system" {
    fn BCryptGenRandom(h:Handle,p:*mut u8,n:u32,flags:u32)->i32;
    fn BCryptOpenAlgorithmProvider(h:*mut Handle,a:*const u16,i:*const u16,f:u32)->i32;
    fn BCryptCreateHash(a:Handle,h:*mut Handle,o:*mut u8,n:u32,s:*const u8,l:u32,f:u32)->i32;
    fn BCryptHashData(h:Handle,p:*const u8,n:u32,f:u32)->i32;
    fn BCryptFinishHash(h:Handle,p:*mut u8,n:u32,f:u32)->i32;
    fn BCryptDestroyHash(h:Handle)->i32;
    fn BCryptCloseAlgorithmProvider(h:Handle,f:u32)->i32;
}
fn wide(s:&str)->Vec<u16>{s.encode_utf16().chain(Some(0)).collect()}
pub fn random()->Result<[u8;32],&'static str>{let mut b=[0;32];if unsafe{BCryptGenRandom(null_mut(),b.as_mut_ptr(),32,2)}<0{Err("secure random unavailable")}else{Ok(b)}}
pub fn digest(reader:&mut impl Read)->Result<[u8;32],&'static str>{
    struct Alg(Handle);impl Drop for Alg{fn drop(&mut self){unsafe{BCryptCloseAlgorithmProvider(self.0,0);}}}
    struct Hash(Handle);impl Drop for Hash{fn drop(&mut self){unsafe{BCryptDestroyHash(self.0);}}}
    let mut a=null_mut();if unsafe{BCryptOpenAlgorithmProvider(&mut a,wide("SHA256").as_ptr(),null(),0)}<0{return Err("hash initialization failed");}
    let a=Alg(a);let mut h=null_mut();if unsafe{BCryptCreateHash(a.0,&mut h,null_mut(),0,null(),0,0)}<0{return Err("hash creation failed");}
    let h=Hash(h);let mut chunk=[0u8;65536];
    loop{let n=reader.read(&mut chunk).map_err(|_|"file hash read failed")?;if n==0{break;}if unsafe{BCryptHashData(h.0,chunk.as_ptr(),n as u32,0)}<0{return Err("hash update failed");}}
    let mut out=[0;32];if unsafe{BCryptFinishHash(h.0,out.as_mut_ptr(),32,0)}<0{return Err("hash finish failed");}Ok(out)
}
pub fn base64(bytes:&[u8])->String{
    const ABC:&[u8]=b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    let mut out=String::new();for c in bytes.chunks(3){let n=((c[0] as u32)<<16)|((c.get(1).copied().unwrap_or(0) as u32)<<8)|c.get(2).copied().unwrap_or(0) as u32;
        out.push(ABC[((n>>18)&63)as usize]as char);out.push(ABC[((n>>12)&63)as usize]as char);
        if c.len()>1{out.push(ABC[((n>>6)&63)as usize]as char);}if c.len()>2{out.push(ABC[(n&63)as usize]as char);}}
    out
}
#[repr(C)] struct Blob{len:u32,data:*mut u8}
#[link(name="crypt32")]
extern "system"{
    fn CryptProtectData(i:*const Blob,d:*const u16,e:*const Blob,r:*mut c_void,p:*mut c_void,f:u32,o:*mut Blob)->i32;
    fn CryptUnprotectData(i:*const Blob,d:*mut *mut u16,e:*const Blob,r:*mut c_void,p:*mut c_void,f:u32,o:*mut Blob)->i32;
}
#[link(name="kernel32")]extern "system"{fn LocalFree(p:Handle)->Handle;fn GetLastError()->u32;}
pub fn last_error()->u32{unsafe{GetLastError()}}
pub fn protect(data:&[u8],encrypt:bool)->Result<Vec<u8>,&'static str>{
    if data.len()>1024*1024{return Err("credential store exceeds limit");}
    let input=Blob{len:data.len()as u32,data:data.as_ptr()as _};let mut out=Blob{len:0,data:null_mut()};
    let ok=unsafe{if encrypt{CryptProtectData(&input,null(),null(),null_mut(),null_mut(),1,&mut out)}else{CryptUnprotectData(&input,null_mut(),null(),null_mut(),null_mut(),1,&mut out)}};
    if ok==0{return Err("Windows credential protection failed");}
    let result=unsafe{std::slice::from_raw_parts(out.data,out.len as usize).to_vec()};unsafe{LocalFree(out.data as _);}
    Ok(result)
}

pub struct Response{pub status:u32,pub location:Option<String>,pub range:Option<String>,pub body:Vec<u8>}
pub trait Http {fn send(&mut self,host:&str,path:&str,method:&str,headers:&str,body:&[u8])->Result<Response,&'static str>;}
pub struct NativeHttp;
#[link(name="winhttp")]extern "system"{
    fn WinHttpOpen(a:*const u16,t:u32,p:*const u16,b:*const u16,f:u32)->Handle;
    fn WinHttpConnect(s:Handle,h:*const u16,p:u16,r:u32)->Handle;
    fn WinHttpOpenRequest(c:Handle,v:*const u16,p:*const u16,ver:*const u16,r:*const u16,a:*const *const u16,f:u32)->Handle;
    fn WinHttpSetOption(h:Handle,o:u32,b:*const c_void,n:u32)->i32;
    fn WinHttpSetTimeouts(h:Handle,r:i32,c:i32,s:i32,v:i32)->i32;
    fn WinHttpSendRequest(h:Handle,head:*const u16,n:u32,b:*const c_void,l:u32,t:u32,c:usize)->i32;
    fn WinHttpReceiveResponse(h:Handle,r:*mut c_void)->i32;
    fn WinHttpQueryHeaders(h:Handle,i:u32,n:*const u16,b:*mut c_void,l:*mut u32,x:*mut u32)->i32;
    fn WinHttpReadData(h:Handle,b:*mut c_void,n:u32,r:*mut u32)->i32;
    fn WinHttpCloseHandle(h:Handle)->i32;
}
struct Owned(Handle);impl Drop for Owned{fn drop(&mut self){unsafe{WinHttpCloseHandle(self.0);}}}
fn owned(p:Handle)->Result<Owned,&'static str>{if p.is_null(){Err("HTTPS initialization failed")}else{Ok(Owned(p))}}
fn header(h:Handle,name:&str)->Option<String>{
    let mut buf=[0u16;4096];let mut n=8192;
    if unsafe{WinHttpQueryHeaders(h,65535,wide(name).as_ptr(),buf.as_mut_ptr()as _,&mut n,null_mut())}==0{return None;}
    Some(String::from_utf16_lossy(&buf[..(n as usize/2).min(buf.len())]).trim_end_matches('\0').into())
}
impl Http for NativeHttp{
    fn send(&mut self,host:&str,path:&str,method:&str,headers:&str,body:&[u8])->Result<Response,&'static str>{
        if !["www.googleapis.com","oauth2.googleapis.com"].contains(&host)||!path.starts_with('/')||path.len()>8192||!path.is_ascii()||path.bytes().any(|b|b<=32||b==127)||path.contains(['\\','#'])||body.len()>8*1024*1024{return Err("invalid YouTube HTTPS request");}
        let deadline=Instant::now()+Duration::from_secs(35);
        let s=owned(unsafe{WinHttpOpen(wide("Cof-Ai YouTube/1").as_ptr(),4,null(),null(),0)})?;
        let c=owned(unsafe{WinHttpConnect(s.0,wide(host).as_ptr(),443,0)})?;
        let r=owned(unsafe{WinHttpOpenRequest(c.0,wide(method).as_ptr(),wide(path).as_ptr(),null(),null(),null(),0x00800000)})?;
        let disabled=7u32;let retries=0u32;
        if unsafe{WinHttpSetOption(r.0,63,&disabled as *const _ as _,4)}==0||unsafe{WinHttpSetOption(r.0,5,&retries as *const _ as _,4)}==0||unsafe{WinHttpSetTimeouts(r.0,5000,5000,30000,30000)}==0{return Err("HTTPS safety options failed");}
        let h=wide(headers);
        if unsafe{WinHttpSendRequest(r.0,h.as_ptr(),(h.len()-1)as u32,if body.is_empty(){null()}else{body.as_ptr()as _},body.len()as u32,body.len()as u32,0)}==0{return Err("HTTPS send failed; outcome unknown; not retried");}
        if unsafe{WinHttpReceiveResponse(r.0,null_mut())}==0{return Err("HTTPS response failed; outcome unknown; not retried");}
        let mut status=0;let mut n=4;
        if unsafe{WinHttpQueryHeaders(r.0,19|0x20000000,null(),&mut status as *mut _ as _,&mut n,null_mut())}==0{return Err("HTTPS status unavailable; outcome unknown");}
        let mut out=Response{status,location:header(r.0,"Location"),range:header(r.0,"Range"),body:Vec::new()};
        loop{
            let remaining=deadline.saturating_duration_since(Instant::now()).as_millis().min(30000)as i32;
            if remaining==0{return Err("HTTPS read timed out; outcome unknown");}
            if unsafe{WinHttpSetTimeouts(r.0,remaining,remaining,remaining,remaining)}==0{return Err("HTTPS deadline failed");}
            let mut chunk=[0u8;8192];let mut count=0;
            if unsafe{WinHttpReadData(r.0,chunk.as_mut_ptr()as _,8192,&mut count)}==0{return Err("HTTPS read failed; outcome unknown");}
            if count==0{break;}if out.body.len()+count as usize>512*1024{return Err("HTTPS response exceeds limit; outcome unknown");}
            out.body.extend_from_slice(&chunk[..count as usize]);
        }Ok(out)
    }
}
