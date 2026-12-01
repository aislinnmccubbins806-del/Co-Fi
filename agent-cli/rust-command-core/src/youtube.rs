//! YouTube account and publishing workflow. Credentials and network calls stay in Rust.
use std::{collections::HashMap,fs::{self,File,OpenOptions},io::{Read,Write,Seek,SeekFrom},net::TcpListener,
    os::windows::fs::OpenOptionsExt,path::{Path,PathBuf},time::{Duration,Instant}};
use serde::Deserialize;
use serde_json::{json,Value};
use crate::youtube_native::{self as native,Http,Response};
const SCOPE:&str="https://www.googleapis.com/auth/youtube.force-ssl";
const API:&str="www.googleapis.com";
const CHUNK:usize=8*1024*1024;
pub fn encode(s:&str)->String{s.bytes().map(|b|if b.is_ascii_alphanumeric()||b"-_.~".contains(&b){(b as char).to_string()}else{format!("%{b:02X}")}).collect()}
fn form(values:&[(&str,&str)])->Vec<u8>{values.iter().map(|(k,v)|format!("{}={}",encode(k),encode(v))).collect::<Vec<_>>().join("&").into_bytes()}
fn text<'a>(v:&'a Value,k:&str)->Result<&'a str,&'static str>{v.get(k).and_then(Value::as_str).ok_or("required text field missing")}
fn token(v:&Value,k:&str)->Result<String,&'static str>{let s=text(v,k)?;if s.is_empty()||s.len()>8192||!s.bytes().all(|b|b.is_ascii_graphic()){return Err("invalid credential response");}Ok(s.into())}
fn video_id(s:&str)->bool{s.len()==11&&s.bytes().all(|b|b.is_ascii_alphanumeric()||b==b'_'||b==b'-')}
fn response(r:Response)->Result<Value,&'static str>{if !(200..300).contains(&r.status){return Err("YouTube HTTP request rejected; check API enablement, quota, consent and permissions; not retried");}serde_json::from_slice(&r.body).map_err(|_|"invalid YouTube JSON response; outcome may be unknown")}
fn decode(s:&str)->Result<String,&'static str>{let mut bytes=Vec::new();let mut i=0;let b=s.as_bytes();while i<b.len(){if b[i]==b'%'{if i+2>=b.len(){return Err("invalid callback encoding");}bytes.push(u8::from_str_radix(std::str::from_utf8(&b[i+1..i+3]).map_err(|_|"invalid callback encoding")?,16).map_err(|_|"invalid callback encoding")?);i+=3;}else{bytes.push(if b[i]==b'+'{b' '}else{b[i]});i+=1;}}String::from_utf8(bytes).map_err(|_|"invalid callback text")}
fn callback(target:&str,state:&str)->Result<String,&'static str>{
    let query=target.strip_prefix("/oauth2callback?").ok_or("wrong callback path")?;let mut values=HashMap::new();
    for pair in query.split('&'){let(k,v)=pair.split_once('=').ok_or("invalid callback")?;if values.insert(decode(k)?,decode(v)?).is_some(){return Err("duplicate callback field");}}
    if values.get("state").map(String::as_str)!=Some(state){return Err("OAuth state mismatch");}
    if values.contains_key("error"){return Err("Google authorization was declined");}
    values.remove("code").filter(|v|!v.is_empty()&&v.len()<=4096).ok_or("authorization code missing")
}
struct Consent{listener:TcpListener,state:String,verifier:String,redirect:String,client:Value,expires:Instant}
struct Pending{id:u64,request:Value,approved:bool,file:Option<File>}
#[derive(Deserialize)]#[serde(deny_unknown_fields)]
struct Upload{file:String,title:String,description:String,category_id:String,made_for_kids:bool,contains_synthetic_media:bool,#[serde(default)]tags:Vec<String>}
pub trait Vault { fn protect(&self, data:&[u8], encrypt:bool)->Result<Vec<u8>,&'static str>; }
pub struct WindowsVault;
impl Vault for WindowsVault { fn protect(&self,data:&[u8],encrypt:bool)->Result<Vec<u8>,&'static str>{native::protect(data,encrypt)} }
pub struct Youtube<H:Http,V:Vault=WindowsVault>{http:H,vault:V,root:PathBuf,home:PathBuf,_lock:File,store:Value,access:String,expiry:Instant,
    consent:Option<Consent>,pending:Option<Pending>,next:u64,audit:Vec<Value>}
impl<H:Http> Youtube<H,WindowsVault>{
    pub fn open(http:H,workspace:&Path,home:&Path)->Result<Self,&'static str>{Self::with_vault(http,workspace,home,WindowsVault)}
}
impl<H:Http,V:Vault> Youtube<H,V>{
    pub fn with_vault(http:H,workspace:&Path,home:&Path,vault:V)->Result<Self,&'static str>{
        let root=workspace.canonicalize().map_err(|_|"workspace unavailable")?;
        fs::create_dir_all(home).map_err(|_|"YouTube settings folder unavailable")?;
        let home=home.canonicalize().map_err(|_|"YouTube settings folder unavailable")?;
        let lock=OpenOptions::new().read(true).write(true).create(true).truncate(false).share_mode(0).open(home.join("account.lock")).map_err(|_|"YouTube account already open in another helper, or settings folder inaccessible")?;
        let path=home.join("account.bin");
        let store=if path.exists(){
            let mut data=Vec::new();File::open(path).map_err(|_|"credential store unavailable")?.take(1024*1024+1).read_to_end(&mut data).map_err(|_|"credential store unavailable")?;
            serde_json::from_slice(&vault.protect(&data,false)?).map_err(|_|"credential store invalid")?
        }else{json!({"version":1,"auth":null,"jobs":{}})};
        if store.get("version")!=Some(&json!(1))||!store.get("jobs").is_some_and(Value::is_object){return Err("unsupported YouTube store");}
        Ok(Self{http,vault,root,home,_lock:lock,store,access:String::new(),expiry:Instant::now(),consent:None,pending:None,next:1,audit:Vec::new()})
    }
    fn persist(&self)->Result<(),&'static str>{
        let bytes=self.vault.protect(&serde_json::to_vec(&self.store).map_err(|_|"credential serialization failed")?,true)?;
        let temp=self.home.join(format!("account-{}.tmp",native::base64(&native::random()?)));
        let mut file=OpenOptions::new().write(true).create_new(true).open(&temp).map_err(|_|"credential store cannot be written")?;
        file.write_all(&bytes).and_then(|_|file.sync_all()).map_err(|_|"credential store cannot be flushed")?;drop(file);
        fs::rename(&temp,self.home.join("account.bin")).map_err(|_|"credential store cannot be replaced")
    }
    fn auth(&self)->Result<&Value,&'static str>{self.store.get("auth").filter(|v|v.is_object()).ok_or("Channel is not connected. Use /youtube setup, then /youtube connect CLIENT.json")}
    fn refresh(&mut self)->Result<(),&'static str>{
        if !self.access.is_empty()&&Instant::now()<self.expiry{return Ok(());}
        let a=self.auth()?;let body=form(&[("client_id",text(&a["client"],"client_id")?),("client_secret",text(&a["client"],"client_secret")?),("refresh_token",text(a,"refresh_token")?),("grant_type","refresh_token")]);
        let r=response(self.http.send("oauth2.googleapis.com","/token","POST","Content-Type: application/x-www-form-urlencoded\r\n",&body)?)?;
        self.access=token(&r,"access_token")?;self.expiry=Instant::now()+Duration::from_secs(r["expires_in"].as_u64().unwrap_or(300).saturating_sub(60).min(3600));Ok(())
    }
    fn send(&mut self,path:&str,method:&str,extra:&str,body:&[u8])->Result<Response,&'static str>{
        self.refresh()?;
        let r=self.http.send(API,path,method,&format!("Authorization: Bearer {}\r\n{}",self.access,extra),body)?;
        let auth=self.auth()?;
        for secret in [self.access.as_str(),auth["refresh_token"].as_str().unwrap_or(""),auth["client"]["client_secret"].as_str().unwrap_or("")]{
            if !secret.is_empty()&&r.body.windows(secret.len()).any(|w|w==secret.as_bytes()){return Err("credential reflected in response; withheld");}
        }Ok(r)
    }
    fn get(&mut self,path:&str)->Result<Value,&'static str>{response(self.send(path,"GET","Accept: application/json\r\n",&[])?) }
    fn channel_id(&self)->Result<String,&'static str>{Ok(text(&self.auth()?["channel"],"id")?.into())}
    fn begin(&mut self,path:&str)->Result<Value,&'static str>{
        if self.pending.is_some()||self.consent.is_some(){return Err("finish the pending review or sign-in first");}
        let canary=native::random()?;let encrypted=self.vault.protect(&canary,true)?;
        if self.vault.protect(&encrypted,false)?!=canary{return Err("credential storage verification failed; authorization not started");}
        let mut bytes=Vec::new();File::open(path).map_err(|_|"Desktop OAuth client file unavailable")?.take(65537).read_to_end(&mut bytes).map_err(|_|"cannot read OAuth client")?;
        if bytes.len()>65536{return Err("OAuth client file too large");}
        let v:Value=serde_json::from_slice(&bytes).map_err(|_|"expected Google Desktop OAuth JSON")?;
        let installed=v.get("installed").ok_or("Google Desktop OAuth client required; web clients are not supported")?;
        let id=token(installed,"client_id")?;let secret=token(installed,"client_secret")?;
        if !id.ends_with(".apps.googleusercontent.com"){return Err("unexpected Google client id");}
        let listener=TcpListener::bind("127.0.0.1:0").map_err(|_|"cannot bind local OAuth callback")?;listener.set_nonblocking(true).map_err(|_|"cannot configure callback")?;
        let redirect=format!("http://127.0.0.1:{}/oauth2callback",listener.local_addr().map_err(|_|"callback unavailable")?.port());
        let state=native::base64(&native::random()?);let verifier=native::base64(&native::random()?);let challenge=native::base64(&native::digest(&mut verifier.as_bytes())?);
        let query=String::from_utf8(form(&[("client_id",&id),("redirect_uri",&redirect),("response_type","code"),("scope",SCOPE),("access_type","offline"),("prompt","consent select_account"),("state",&state),("code_challenge",&challenge),("code_challenge_method","S256")])).unwrap();
        self.consent=Some(Consent{listener,state,verifier,redirect,client:json!({"client_id":id,"client_secret":secret}),expires:Instant::now()+Duration::from_secs(180)});
        Ok(json!({"authorization_url":format!("https://accounts.google.com/o/oauth2/v2/auth?{query}"),"expires_in":180,"scope":SCOPE}))
    }
    fn finish(&mut self)->Result<Value,&'static str>{
        let consent=self.consent.take().ok_or("no pending Google consent")?;
        let code=loop{
            if Instant::now()>consent.expires{return Err("Google consent expired; no channel connection saved");}
            match consent.listener.accept(){
                Ok((mut stream,_))=>{
                    let _=stream.set_read_timeout(Some(Duration::from_secs(2)));let _=stream.set_write_timeout(Some(Duration::from_secs(2)));
                    let mut buf=Vec::new();let mut b=[0;1024];
                    while buf.len()<8192&&!buf.windows(4).any(|w|w==b"\r\n\r\n"){match stream.read(&mut b){Ok(0)|Err(_)=>break,Ok(n)=>buf.extend_from_slice(&b[..n])}}
                    let s=String::from_utf8_lossy(&buf);let line=s.lines().next().unwrap_or("");let mut parts=line.split_whitespace();
                    let result=if parts.next()==Some("GET"){callback(parts.next().unwrap_or(""),&consent.state)}else{Err("invalid callback method")};
                    let ok=result.is_ok();let body=if ok{"Authorization received. Return to Cof-Ai to check the connected channel."}else{"Authorization callback rejected. Return to Cof-Ai."};
                    let _=write!(stream,"HTTP/1.1 {}\r\nContent-Type: text/plain\r\nCache-Control: no-store\r\nConnection: close\r\nContent-Length: {}\r\n\r\n{}",if ok{"200 OK"}else{"400 Bad Request"},body.len(),body);
                    if result==Err("Google authorization was declined"){return Err("Google authorization was declined");}if let Ok(code)=result{break code;}
                },Err(e)if e.kind()==std::io::ErrorKind::WouldBlock=>std::thread::sleep(Duration::from_millis(50)),Err(_)=>return Err("OAuth callback failed"),
            }
        };
        let body=form(&[("client_id",text(&consent.client,"client_id")?),("client_secret",text(&consent.client,"client_secret")?),("code",&code),("code_verifier",&consent.verifier),("redirect_uri",&consent.redirect),("grant_type","authorization_code")]);
        let result=response(self.http.send("oauth2.googleapis.com","/token","POST","Content-Type: application/x-www-form-urlencoded\r\n",&body)?)?;
        if !text(&result,"scope")?.split_whitespace().any(|s|s==SCOPE){return Err("required YouTube scope not granted");}
        let refresh=token(&result,"refresh_token")?;let access=token(&result,"access_token")?;
        let raw_channel=self.http.send(API,"/youtube/v3/channels?part=snippet,contentDetails,statistics&mine=true","GET",&format!("Authorization: Bearer {access}\r\n"),&[])?;
        for secret in [access.as_str(),refresh.as_str(),text(&consent.client,"client_secret")?]{if raw_channel.body.windows(secret.len()).any(|w|w==secret.as_bytes()){return Err("credential reflected in channel response; withheld");}}
        let channel_response=response(raw_channel)?;
        let items=channel_response["items"].as_array().filter(|a|a.len()==1).ok_or("Choose a Google/Brand identity with exactly one YouTube channel")?;
        let channel=items[0].clone();text(&channel,"id")?;
        self.store["auth"]=json!({"client":consent.client,"refresh_token":refresh,"channel":channel});self.persist()?;
        self.access=access;self.expiry=Instant::now()+Duration::from_secs(120);
        Ok(json!({"connected":true,"channel":channel,"tokens_exposed":false}))
    }
    fn upload_file(&self,value:Value)->Result<(Value,File),&'static str>{
        let p:Upload=serde_json::from_value(value).map_err(|_|"upload requires file, title, description, category_id, made_for_kids, contains_synthetic_media and optional tags")?;
        if p.title.trim().is_empty()||p.title.chars().count()>100||p.title.contains(['<','>'])||p.description.len()>5000||p.category_id.is_empty()||p.category_id.len()>3||!p.category_id.bytes().all(|b|b.is_ascii_digit())||p.tags.len()>50||p.tags.iter().map(|t|t.chars().count()+3).sum::<usize>()>500{return Err("invalid or oversized video metadata");}
        let path=Path::new(&p.file);if !path.is_absolute(){return Err("video path must be absolute inside workspace");}
        crate::creative::inside_without_links(&self.root,path)?;
        let mut file=OpenOptions::new().read(true).share_mode(1).open(path).map_err(|_|"video unavailable or writable elsewhere; close its editor before review")?;
        let size=file.metadata().map_err(|_|"video metadata unavailable")?.len();if size==0||size>2*1024*1024*1024{return Err("video must be between 1 byte and 2 GiB for this uploader");}
        let mime=match path.extension().and_then(|s|s.to_str()).unwrap_or("").to_ascii_lowercase().as_str(){"mp4"=>"video/mp4","mov"=>"video/quicktime","webm"=>"video/webm","mkv"=>"video/x-matroska",_=>return Err("supported video files: mp4, mov, webm, mkv")};
        let digest=native::digest(&mut file)?.iter().map(|b|format!("{b:02x}")).collect::<String>();file.seek(SeekFrom::Start(0)).map_err(|_|"video cannot seek")?;
        let metadata=json!({"snippet":{"title":p.title,"description":p.description,"categoryId":p.category_id,"tags":p.tags},"status":{"privacyStatus":"private","selfDeclaredMadeForKids":p.made_for_kids,"containsSyntheticMedia":p.contains_synthetic_media}});
        Ok((json!({"file":p.file,"bytes":size,"sha256":digest,"mime":mime,"metadata":metadata}),file))
    }
    fn own_video(&mut self,id:&str)->Result<Value,&'static str>{
        if !video_id(id){return Err("invalid YouTube video id");}
        let result=self.get(&format!("/youtube/v3/videos?part=snippet,status,processingDetails&id={id}"))?;
        let item=result["items"].as_array().filter(|v|v.len()==1).and_then(|v|v.first()).ok_or("video unavailable")?;
        if text(&item["snippet"],"channelId")?!=self.channel_id()?{return Err("video does not belong to the connected channel");}Ok(item.clone())
    }
    fn stage(&mut self,params:Value)->Result<Value,&'static str>{
        if self.pending.is_some()||self.consent.is_some(){return Err("finish pending YouTube review or consent first");}
        if params.as_object().map(|m|m.len())!=Some(2)||!params["arguments"].is_object(){return Err("expected tool and arguments");}
        let tool=text(&params,"tool")?;let args=&params["arguments"];let mut file=None;
        let mut review=match tool{
            "prepare_upload"|"upload_private"=>{let(p,f)=self.upload_file(args.clone())?;file=Some(f);p},
            "publish"=>{
                exact(args,&["video_id"])?;let id=text(args,"video_id")?;
                if self.store["last_publish"]["video_id"]==id&&self.store["last_publish"]["state"]=="sent_outcome_unknown"{return Err("A previous publication outcome is unknown. Inspect video or YouTube Studio; no automatic retry.");}
                let v=self.own_video(id)?;
                if v["status"]["privacyStatus"]!="private"||v["status"]["uploadStatus"]!="processed"||v["status"].get("publishAt").is_some(){return Err("Publishing requires a processed private video without a scheduled publication");}
                let mut status=serde_json::Map::new();for key in ["license","embeddable","publicStatsViewable","selfDeclaredMadeForKids","containsSyntheticMedia"]{if let Some(value)=v["status"].get(key){status.insert(key.into(),value.clone());}}
                status.insert("privacyStatus".into(),json!("public"));
                json!({"video_id":id,"title":v["snippet"]["title"],"description":v["snippet"]["description"],"etag":v["etag"],"before":"private","after":"public","body":{"id":id,"status":status},"watch_url":format!("https://www.youtube.com/watch?v={id}")})
            },
            "channel"=>{exact(args,&[])?;json!({})},
            "videos"=>{if args.as_object().unwrap().keys().any(|k|k!="page_token"){return Err("videos accepts only optional page_token");}if args.get("page_token").is_some_and(|v|!v.is_string()||v.as_str().unwrap().len()>512){return Err("invalid page token");}args.clone()},
            "video"=>{exact(args,&["video_id"])?;if !video_id(text(args,"video_id")?){return Err("invalid video id");}args.clone()},
            "upload_status"|"resume_upload"=>{
                exact(args,&["job_id"])?;let id=text(args,"job_id")?;let job=self.store["jobs"].get(id).ok_or("unknown upload job")?.clone();
                if job["channel_id"]!=self.channel_id()?{return Err("upload job belongs to another channel");}
                if tool=="resume_upload"{
                    if job["state"]=="complete"{return Err("upload already complete; no replay");}
                    let metadata=&job["plan"]["metadata"];
                    let(p,f)=self.upload_file(json!({"file":job["plan"]["file"],"title":metadata["snippet"]["title"],"description":metadata["snippet"]["description"],"category_id":metadata["snippet"]["categoryId"],"tags":metadata["snippet"]["tags"],"made_for_kids":metadata["status"]["selfDeclaredMadeForKids"],"contains_synthetic_media":metadata["status"]["containsSyntheticMedia"]}))?;
                    if p["sha256"]!=job["plan"]["sha256"]||p["bytes"]!=job["plan"]["bytes"]{return Err("upload source changed; cannot resume");}file=Some(f);
                }
                json!({"job_id":id,"plan":job["plan"],"state":job["state"]})
            },_=>return Err("unknown YouTube tool"),
        };
        if tool!="prepare_upload"{review["channel"]=self.auth()?["channel"].clone();}
        if tool=="upload_private"{
            let channel=self.channel_id()?;
            if self.store["jobs"].as_object().unwrap().values().any(|j|j["channel_id"]==channel&&j["plan"]["sha256"]==review["sha256"]&&j["state"]!="initiation_rejected"){return Err("This file already has an upload record. Check upload_status or resume_upload; do not create a duplicate.");}
        }
        let id=self.next;self.next+=1;review["tool"]=json!(tool);
        self.pending=Some(Pending{id,request:review.clone(),approved:false,file});
        Ok(json!({"id":id,"status":"pending","request":review}))
    }
    fn upload_path(url:&str)->Result<&str,&'static str>{let path=url.strip_prefix("https://www.googleapis.com").ok_or("unexpected upload host; credential not sent")?;
        if !path.starts_with("/upload/youtube/v3/videos?")||!path.contains("upload_id=")||!path.is_ascii()||path.bytes().any(|b|b<=32||b==127)||path.contains(['\\','#'])||path.len()>8192{return Err("invalid resumable upload URL");}Ok(path)}
    fn completed_job(&mut self,id:&str,result:Value)->Result<Value,&'static str>{
        let video=text(&result,"id")?;if !video_id(video){return Err("upload returned invalid video id; inspect status");}
        if result["status"]["privacyStatus"]!="private"||result["snippet"]["channelId"]!=self.store["jobs"][id]["channel_id"]{
            self.store["jobs"][id]["state"]=json!("unexpected_completion_metadata");self.store["jobs"][id]["video_id"]=json!(video);self.persist()?;
            return Err("Upload response did not confirm the expected channel and private visibility. Inspect YouTube Studio; do not upload again.");
        }
        self.store["jobs"][id]["state"]=json!("complete");self.store["jobs"][id]["video_id"]=json!(video);self.persist()?;
        Ok(json!({"job_id":id,"state":"complete","video_id":video,"requested_visibility":"private","result":result,"next":"Inspect processing with video, then request publish separately."}))
    }
    fn transfer(&mut self,id:&str,file:&mut File,resume:bool)->Result<Value,&'static str>{
        let job=self.store["jobs"][id].clone();let total=job["plan"]["bytes"].as_u64().ok_or("invalid upload record")?;
        let path=Self::upload_path(text(&job,"url")?)?.to_owned();let mut offset=0;
        if resume{
            let r=self.send(&path,"PUT",&format!("Content-Range: bytes */{total}\r\n"),&[])?;
            if (200..300).contains(&r.status){return self.completed_job(id,response(r)?);}
            if r.status!=308{return Err("upload session unavailable; inspect channel before a new upload");}offset=range_offset(r.range.as_deref(),total)?;
        }
        file.seek(SeekFrom::Start(offset)).map_err(|_|"cannot seek upload file")?;
        let deadline=Instant::now()+Duration::from_secs(235);
        while offset<total{
            if Instant::now()>deadline{return Err("upload paused at time limit; use upload_status then explicitly resume_upload");}
            let size=(total-offset).min(CHUNK as u64)as usize;let mut bytes=vec![0;size];file.read_exact(&mut bytes).map_err(|_|"video source read failed")?;
            let end=offset+size as u64-1;
            let r=self.send(&path,"PUT",&format!("Content-Type: {}\r\nContent-Range: bytes {offset}-{end}/{total}\r\n",text(&job["plan"],"mime")?),&bytes)?;
            if (200..300).contains(&r.status){if end+1!=total{return Err("unexpected premature upload completion; inspect channel");}return self.completed_job(id,response(r)?);}
            if r.status!=308||range_offset(r.range.as_deref(),total)?!=end+1{return Err("upload acknowledgement uncertain; use upload_status before explicit resume");}
            offset=end+1;self.store["jobs"][id]["acknowledged_bytes"]=json!(offset);self.persist()?;
        }Err("upload completion not confirmed; use upload_status")
    }
    fn run(&mut self,id:u64)->Result<Value,&'static str>{
        if !self.pending.as_ref().is_some_and(|p|p.id==id&&p.approved){return Err("matching explicit approval required");}
        let mut p=self.pending.take().unwrap();let r=p.request;let tool=text(&r,"tool")?;
        match tool{
            "prepare_upload"=>Ok(json!({"prepared":r,"network_started":false})),
            "channel"=>self.get("/youtube/v3/channels?part=snippet,contentDetails,statistics&mine=true"),
            "videos"=>{let playlist=text(&self.auth()?["channel"]["contentDetails"]["relatedPlaylists"],"uploads")?.to_owned();self.get(&format!("/youtube/v3/playlistItems?part=snippet,contentDetails&fields=nextPageToken,items(id,snippet(title,publishedAt,resourceId),contentDetails(videoId,videoPublishedAt))&maxResults=25&playlistId={}&pageToken={}",encode(&playlist),encode(r["page_token"].as_str().unwrap_or(""))))},
            "video"=>{let v=self.own_video(text(&r,"video_id")?)?;if v["status"]["privacyStatus"]=="public"&&self.store["last_publish"]["video_id"]==v["id"]{self.store["last_publish"]["state"]=json!("public_observed");self.persist()?;}Ok(v)},
            "publish"=>{
                let id=text(&r,"video_id")?;let latest=self.own_video(id)?;
                if latest["etag"]!=r["etag"]||latest["status"]["privacyStatus"]!="private"{return Err("video changed since review; prepare a new publish request");}
                let etag=text(&r,"etag")?;if etag.chars().any(char::is_control){return Err("invalid video revision");}
                self.refresh()?;
                self.store["last_publish"]=json!({"video_id":id,"state":"sent_outcome_unknown"});self.persist()?;
                let reply=self.send("/youtube/v3/videos?part=status","PUT",&format!("Content-Type: application/json\r\nIf-Match: {etag}\r\n"),&serde_json::to_vec(&r["body"]).unwrap())?;
                if [400,401,403,404,409,412].contains(&reply.status){self.store["last_publish"]["state"]=json!("rejected");self.store["last_publish"]["http_status"]=json!(reply.status);self.persist()?;return Err("YouTube rejected publication; inspect status and correct the cause before a new reviewed request");}
                let result=response(reply)?;
                if result["id"]!=id||result["status"]["privacyStatus"]!="public"{return Err("publication not confirmed; inspect video; do not retry blindly");}
                self.store["last_publish"]["state"]=json!("public_confirmed");self.persist()?;Ok(result)
            },
            "upload_private"=>{
                if self.store["jobs"].as_object().unwrap().len()>=100{return Err("upload history limit reached");}
                let id=native::base64(&native::random()?);let channel=self.channel_id()?;
                self.store["jobs"][&id]=json!({"channel_id":channel,"plan":r,"state":"initiating_outcome_unknown"});self.persist()?;
                let result=self.send("/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status&notifySubscribers=false","POST",&format!("Content-Type: application/json\r\nX-Upload-Content-Length: {}\r\nX-Upload-Content-Type: {}\r\n",r["bytes"],text(&r,"mime")?),&serde_json::to_vec(&r["metadata"]).unwrap())?;
                if !(200..300).contains(&result.status){if [400,401,403,404,409,412].contains(&result.status){self.store["jobs"][&id]["state"]=json!("initiation_rejected");self.persist()?;}return Err("upload initiation failed; inspect jobs before another attempt");}
                let url=result.location.ok_or("upload session URL missing; no video bytes sent")?;Self::upload_path(&url)?;
                self.store["jobs"][&id]["url"]=json!(url);self.store["jobs"][&id]["state"]=json!("incomplete_or_unknown");self.persist()?;
                self.transfer(&id,p.file.as_mut().ok_or("reviewed file unavailable")?,false)
            },
            "resume_upload"=>self.transfer(text(&r,"job_id")?,p.file.as_mut().ok_or("reviewed file unavailable")?,true),
            "upload_status"=>{
                let id=text(&r,"job_id")?;let job=self.store["jobs"][id].clone();
                if job["state"]=="complete"{return Ok(json!({"job_id":id,"state":"complete","video_id":job["video_id"]}));}
                let path=Self::upload_path(text(&job,"url")?)?.to_owned();let total=job["plan"]["bytes"].as_u64().ok_or("invalid upload record")?;
                let result=self.send(&path,"PUT",&format!("Content-Range: bytes */{total}\r\n"),&[])?;
                if (200..300).contains(&result.status){return self.completed_job(id,response(result)?);}
                if result.status!=308{return Err("upload status unavailable; inspect channel before any new upload");}
                Ok(json!({"job_id":id,"state":"incomplete","acknowledged_bytes":range_offset(result.range.as_deref(),total)?,"total_bytes":total,"resumed":false}))
            },_=>Err("unknown tool"),
        }
    }
    pub fn handle(&mut self,method:&str,params:Value)->Result<Value,&'static str>{
        match method{
            "doctor"=>{let random=native::random()?;let digest=native::digest(&mut random.as_slice())?;let protected=native::protect(&random,true);let recovered=protected.and_then(|b|native::protect(&b,false));let win_error=if recovered.is_err(){Some(native::last_error())}else{None};let encryption=recovered.is_ok_and(|b|b==random);Ok(json!({"version":1,"windows_error_code":win_error,"windows_credential_encryption":encryption,"secure_random":true,"sha256":digest.len()==32,"network_tested":false,"channel_verified":false,"ready_for_oauth":encryption}))},
            "open"|"status"=>Ok(json!({"version":1,"connected":self.store["auth"].is_object(),"channel":self.store["auth"]["channel"],"transport":"rust","last_publish":self.store["last_publish"]})),
            "connect_begin"=>self.begin(text(&params,"client_file")?),"connect_finish"=>self.finish(),
            "connect_cancel"=>{self.consent=None;Ok(json!({"cancelled":true}))},
            "disconnect"=>{if self.pending.is_some(){return Err("resolve pending review before disconnecting");}self.consent=None;self.access.clear();self.store["auth"]=Value::Null;self.persist()?;Ok(json!({"disconnected_locally":true,"google_grant_revoked":false,"revoke_url":"https://myaccount.google.com/permissions"}))},
            "tools"=>Ok(json!({"tools":["prepare_upload","channel","videos","video","upload_private","upload_status","resume_upload","publish"]})),
            "describe"=>describe(text(&params,"name")?),
            "jobs"=>Ok(json!({"jobs":self.store["jobs"].as_object().unwrap().iter().map(|(id,j)|json!({"job_id":id,"state":j["state"],"video_id":j["video_id"],"title":j["plan"]["metadata"]["snippet"]["title"],"acknowledged_bytes":j["acknowledged_bytes"]})).collect::<Vec<_>>()})),
            "audit"=>Ok(json!({"events":self.audit})),
            "stage"=>self.stage(params),
            "decide"=>{let id=params["id"].as_u64().ok_or("invalid review id")?;let allow=params["allow"].as_bool().ok_or("invalid decision")?;let p=self.pending.as_mut().filter(|p|p.id==id&&!p.approved).ok_or("stale or consumed review")?;if allow{p.approved=true;}else{self.pending=None;}self.record(id,if allow{"approved"}else{"denied"});Ok(json!({}))},
            "withdraw"=>{let id=params["id"].as_u64().ok_or("invalid review id")?;if !self.pending.as_ref().is_some_and(|p|p.id==id){return Err("stale review");}self.pending=None;self.record(id,"withdrawn");Ok(json!({}))},
            "run"=>{let id=params["id"].as_u64().ok_or("invalid review id")?;let result=self.run(id);self.record(id,if result.is_ok(){"response_received"}else{"failed_or_unknown"});result},
            _=>Err("unknown YouTube method"),
        }
    }
    fn record(&mut self,id:u64,status:&str){if self.audit.len()>=256{self.audit.remove(0);}self.audit.push(json!({"id":id,"status":status}));}
}
fn exact(v:&Value,keys:&[&str])->Result<(),&'static str>{let m=v.as_object().ok_or("expected arguments object")?;if m.len()!=keys.len()||keys.iter().any(|k|!m.contains_key(*k)){Err("unexpected arguments")}else{Ok(())}}
fn range_offset(range:Option<&str>,total:u64)->Result<u64,&'static str>{match range{None=>Ok(0),Some(r)=>r.strip_prefix("bytes=0-").and_then(|s|s.parse::<u64>().ok()).and_then(|n|n.checked_add(1)).filter(|n|*n<=total).ok_or("invalid upload range acknowledgement")}}
fn describe(name:&str)->Result<Value,&'static str>{
    let (required,properties)=match name{
        "prepare_upload"|"upload_private"=>(vec!["file","title","description","category_id","made_for_kids","contains_synthetic_media"],json!({"file":{"type":"string","description":"Absolute workspace video path; 1 byte to 2 GiB, MP4/MOV/WebM/MKV"},"title":{"type":"string","maxLength":100},"description":{"type":"string","description":"At most 5000 UTF-8 bytes"},"category_id":{"type":"string"},"made_for_kids":{"type":"boolean"},"contains_synthetic_media":{"type":"boolean"},"tags":{"type":"array","items":{"type":"string"}}})),
        "video"|"publish"=>(vec!["video_id"],json!({"video_id":{"type":"string","minLength":11,"maxLength":11}})),
        "upload_status"|"resume_upload"=>(vec!["job_id"],json!({"job_id":{"type":"string"}})),
        "channel"=>(vec![],json!({})),"videos"=>(vec![],json!({"page_token":{"type":"string"}})),_=>return Err("unknown YouTube tool"),
    };Ok(json!({"name":name,"inputSchema":{"type":"object","properties":properties,"required":required,"additionalProperties":false},"requires_explicit_review":true,"upload_visibility":"private","publish_is_separate":true}))
}

#[cfg(test)]
mod tests{
    use super::*;
    use std::collections::VecDeque;
    struct Fake{replies:VecDeque<Result<Response,&'static str>>,calls:Vec<(String,String,String,Vec<u8>)>}
    impl Http for Fake{fn send(&mut self,host:&str,path:&str,method:&str,headers:&str,body:&[u8])->Result<Response,&'static str>{
        assert!([API,"oauth2.googleapis.com"].contains(&host));self.calls.push((path.into(),method.into(),headers.into(),body.into()));self.replies.pop_front().expect("unexpected network call")}}
    // Test-only reversible encoding, NOT credential encryption. The executable always uses WindowsVault.
    struct FixtureVault;
    impl Vault for FixtureVault{fn protect(&self,b:&[u8],_:bool)->Result<Vec<u8>,&'static str>{Ok(b.iter().map(|v|v^0xa5).collect())}}
    struct Fixture{path:PathBuf}
    impl Fixture{fn new()->Self{let path=std::env::temp_dir().join(format!("cofai-youtube-test-{}",native::base64(&native::random().unwrap())));fs::create_dir(&path).unwrap();Self{path}}}
    impl Drop for Fixture{fn drop(&mut self){let _=fs::remove_dir_all(&self.path);}}
    fn reply(value:Value)->Result<Response,&'static str>{Ok(Response{status:200,location:None,range:None,body:serde_json::to_vec(&value).unwrap()})}
    fn service(f:&Fixture,replies:Vec<Result<Response,&'static str>>)->Youtube<Fake,FixtureVault>{
        let mut s=Youtube::with_vault(Fake{replies:replies.into(),calls:vec![]},&f.path,&f.path.join("state"),FixtureVault).unwrap();
        s.store["auth"]=json!({"client":{"client_id":"fixture.apps.googleusercontent.com","client_secret":"fixture-secret"},"refresh_token":"fixture-refresh","channel":{"id":"UCfixture","snippet":{"title":"Test channel"},"contentDetails":{"relatedPlaylists":{"uploads":"UUfixture"}}}});
        s.access="fixture-access".into();s.expiry=Instant::now()+Duration::from_secs(3600);s
    }
    fn stage(s:&mut Youtube<Fake,FixtureVault>,tool:&str,args:Value)->u64{s.handle("stage",json!({"tool":tool,"arguments":args})).unwrap()["id"].as_u64().unwrap()}
    fn approve(s:&mut Youtube<Fake,FixtureVault>,id:u64){s.handle("decide",json!({"id":id,"allow":true})).unwrap();}
    fn video(etag:&str,channel:&str,privacy:&str)->Value{json!({"id":"video123456","etag":etag,"snippet":{"channelId":channel,"title":"Fixture title","description":"Fixture description"},"status":{"privacyStatus":privacy,"uploadStatus":"processed","license":"creativeCommon","embeddable":false,"selfDeclaredMadeForKids":false,"containsSyntheticMedia":true}})}
    fn upload(f:&Fixture)->Value{let file=f.path.join("fixture.mp4");fs::write(&file,b"fixture-video-bytes-not-real-media").unwrap();json!({"file":file,"title":"Fixture","description":"Fixture only","category_id":"22","made_for_kids":false,"contains_synthetic_media":true})}
    #[test]fn oauth_pkce_and_callback_state(){
        let verifier="dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk";
        assert_eq!(native::base64(&native::digest(&mut verifier.as_bytes()).unwrap()),"E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM");
        assert_eq!(callback("/oauth2callback?state=correct&code=test%2Bcode","correct").unwrap(),"test+code");
        for url in ["/oauth2callback?state=wrong&code=x","/oauth2callback?state=correct&state=correct&code=x","/oauth2callback?state=correct&error=access_denied","/else?state=correct&code=x"]{assert!(callback(url,"correct").is_err());}
    }
    #[test]#[ignore="Requires normal Windows user profile; run /youtube doctor or the local verification script"]
    fn windows_dpapi_roundtrip(){
        let encrypted=native::protect(b"synthetic-token",true).unwrap();assert!(!encrypted.windows(15).any(|w|w==b"synthetic-token"));assert_eq!(native::protect(&encrypted,false).unwrap(),b"synthetic-token");
    }
    #[test]fn private_upload_freezes_file_and_grants_are_single_use(){
        let f=Fixture::new();let args=upload(&f);let mut s=service(&f,vec![Ok(Response{status:200,location:Some("https://www.googleapis.com/upload/youtube/v3/videos?upload_id=fixture".into()),range:None,body:vec![]}),reply(video("v1","UCfixture","private"))]);
        let id=stage(&mut s,"upload_private",args.clone());assert!(s.handle("run",json!({"id":id})).is_err());assert!(s.http.calls.is_empty());
        assert!(OpenOptions::new().write(true).open(f.path.join("fixture.mp4")).is_err());
        approve(&mut s,id);let result=s.handle("run",json!({"id":id})).unwrap();assert_eq!(result["state"],"complete");assert_eq!(s.http.calls.len(),2);
        let sent:Value=serde_json::from_slice(&s.http.calls[0].3).unwrap();assert_eq!(sent["status"]["privacyStatus"],"private");assert!(s.http.calls[0].0.contains("notifySubscribers=false"));
        assert_eq!(s.http.calls[1].1,"PUT");assert!(s.http.calls[1].2.contains("Content-Range: bytes 0-"));
        assert!(s.handle("run",json!({"id":id})).is_err());assert!(s.handle("stage",json!({"tool":"upload_private","arguments":args})).is_err());
        let persisted=fs::read(f.path.join("state/account.bin")).unwrap();assert!(!persisted.windows(15).any(|w|w==b"fixture-refresh"));
    }
    #[test]fn denial_and_wrong_channel_never_publish(){
        let f=Fixture::new();let mut s=service(&f,vec![reply(json!({"items":[video("v1","UCfixture","private")]})),reply(json!({"items":[video("v1","other-channel","private")]}))]);
        let id=stage(&mut s,"publish",json!({"video_id":"video123456"}));s.handle("decide",json!({"id":id,"allow":false})).unwrap();assert!(s.handle("run",json!({"id":id})).is_err());
        assert!(s.handle("stage",json!({"tool":"publish","arguments":{"video_id":"video123456"}})).is_err());assert!(s.http.calls.iter().all(|c|c.1=="GET"));
    }
    #[test]fn publishing_preserves_status_and_checks_revision(){
        let f=Fixture::new();let v=video("\"revision-1\"","UCfixture","private");let mut s=service(&f,vec![reply(json!({"items":[v.clone()]})),reply(json!({"items":[v]})),reply(video("v2","UCfixture","public"))]);
        let id=stage(&mut s,"publish",json!({"video_id":"video123456"}));approve(&mut s,id);s.handle("run",json!({"id":id})).unwrap();
        let call=&s.http.calls[2];assert_eq!(call.1,"PUT");assert!(call.2.contains("If-Match: \"revision-1\""));let sent:Value=serde_json::from_slice(&call.3).unwrap();assert_eq!(sent["status"]["privacyStatus"],"public");assert_eq!(sent["status"]["license"],"creativeCommon");assert_eq!(sent["status"]["embeddable"],false);assert!(sent.get("snippet").is_none());
        assert!(s.handle("run",json!({"id":id})).is_err());
    }
    #[test]fn changed_video_or_uncertain_publication_cannot_be_replayed(){
        let f=Fixture::new();let mut s=service(&f,vec![reply(json!({"items":[video("v1","UCfixture","private")]})),reply(json!({"items":[video("v2","UCfixture","private")]}))]);
        let id=stage(&mut s,"publish",json!({"video_id":"video123456"}));approve(&mut s,id);assert!(s.handle("run",json!({"id":id})).is_err());assert_eq!(s.http.calls.len(),2);
        s.store["last_publish"]=json!({"video_id":"video123456","state":"sent_outcome_unknown"});assert!(s.handle("stage",json!({"tool":"publish","arguments":{"video_id":"video123456"}})).is_err());assert_eq!(s.http.calls.len(),2);
    }
    #[test]fn interrupted_upload_retains_session_and_status_does_not_resend_bytes(){
        let f=Fixture::new();let args=upload(&f);let mut s=service(&f,vec![Ok(Response{status:200,location:Some("https://www.googleapis.com/upload/youtube/v3/videos?upload_id=fixture".into()),range:None,body:vec![]}),Err("fixture lost connection"),Ok(Response{status:308,location:None,range:Some("bytes=0-7".into()),body:vec![]})]);
        let id=stage(&mut s,"upload_private",args);approve(&mut s,id);assert!(s.handle("run",json!({"id":id})).is_err());let job=s.store["jobs"].as_object().unwrap().keys().next().unwrap().clone();
        assert_eq!(s.store["jobs"][&job]["state"],"incomplete_or_unknown");let id=stage(&mut s,"upload_status",json!({"job_id":job}));approve(&mut s,id);let result=s.handle("run",json!({"id":id})).unwrap();assert_eq!(result["acknowledged_bytes"],8);assert!(s.http.calls[2].3.is_empty());
    }
    #[test]fn refuses_unknown_upload_hosts_and_invalid_metadata(){
        for url in ["https://attacker.test/upload/youtube/v3/videos?upload_id=x","https://www.googleapis.com.evil/upload/youtube/v3/videos?upload_id=x","http://www.googleapis.com/upload/youtube/v3/videos?upload_id=x","https://www.googleapis.com/other?upload_id=x"]{assert!(Youtube::<Fake>::upload_path(url).is_err());}
        assert!(range_offset(Some("bytes=4-8"),100).is_err());assert!(range_offset(Some("bytes=0-999"),10).is_err());
        let f=Fixture::new();let mut args=upload(&f);args["privacyStatus"]=json!("public");let mut s=service(&f,vec![]);assert!(s.handle("stage",json!({"tool":"upload_private","arguments":args})).is_err());assert!(s.http.calls.is_empty());
    }
    #[test]fn explicit_resume_sends_only_server_confirmed_remainder(){
        let f=Fixture::new();let args=upload(&f);let mut s=service(&f,vec![Ok(Response{status:200,location:Some("https://www.googleapis.com/upload/youtube/v3/videos?upload_id=fixture".into()),range:None,body:vec![]}),Err("lost response"),Ok(Response{status:308,location:None,range:Some("bytes=0-7".into()),body:vec![]}),reply(video("v1","UCfixture","private"))]);
        let id=stage(&mut s,"upload_private",args);approve(&mut s,id);assert!(s.handle("run",json!({"id":id})).is_err());let job=s.store["jobs"].as_object().unwrap().keys().next().unwrap().clone();
        let id=stage(&mut s,"resume_upload",json!({"job_id":job}));approve(&mut s,id);let r=s.handle("run",json!({"id":id})).unwrap();assert_eq!(r["state"],"complete");assert!(s.http.calls[2].3.is_empty());assert_eq!(&s.http.calls[3].3,b"video-bytes-not-real-media");assert!(s.http.calls[3].2.contains("Content-Range: bytes 8-"));
    }
    #[test]fn loopback_consent_exchanges_pkce_without_exposing_tokens(){
        let f=Fixture::new();let client=f.path.join("client.json");fs::write(&client,serde_json::to_vec(&json!({"installed":{"client_id":"fixture.apps.googleusercontent.com","client_secret":"fixture-secret"}})).unwrap()).unwrap();
        let mut s=service(&f,vec![reply(json!({"access_token":"new-fixture-access","refresh_token":"new-fixture-refresh","scope":SCOPE,"expires_in":3600})),reply(json!({"items":[{"id":"UCfixture","snippet":{"title":"Fixture channel"}}]}))]);
        let began=s.handle("connect_begin",json!({"client_file":client})).unwrap();assert!(text(&began,"authorization_url").unwrap().starts_with("https://accounts.google.com/o/oauth2/v2/auth?"));
        let c=s.consent.as_ref().unwrap();let address=c.listener.local_addr().unwrap();let state=c.state.clone();
        let browser=std::thread::spawn(move||{let mut socket=std::net::TcpStream::connect(address).unwrap();socket.set_read_timeout(Some(Duration::from_secs(3))).unwrap();write!(socket,"GET /oauth2callback?state={state}&code=fixture-code HTTP/1.1\r\nHost: {address}\r\n\r\n").unwrap();let mut result=String::new();socket.read_to_string(&mut result).unwrap();assert!(result.contains("200 OK"));});
        let result=s.handle("connect_finish",json!({})).unwrap();browser.join().unwrap();let output=result.to_string();assert!(output.contains("UCfixture"));assert!(!output.contains("new-fixture-access"));assert!(!output.contains("new-fixture-refresh"));assert!(String::from_utf8_lossy(&s.http.calls[0].3).contains("code_verifier="));assert_eq!(s.http.calls[0].0,"/token");
    }
    #[test]fn explicit_initiation_rejection_needs_a_new_review_not_an_automatic_retry(){
        let f=Fixture::new();let args=upload(&f);let mut s=service(&f,vec![Ok(Response{status:403,location:None,range:None,body:b"{}".to_vec()})]);
        let id=stage(&mut s,"upload_private",args.clone());approve(&mut s,id);assert!(s.handle("run",json!({"id":id})).is_err());assert_eq!(s.http.calls.len(),1);
        assert_eq!(s.store["jobs"].as_object().unwrap().values().next().unwrap()["state"],"initiation_rejected");
        let next=stage(&mut s,"upload_private",args);assert_ne!(id,next);assert!(s.handle("run",json!({"id":next})).is_err());assert_eq!(s.http.calls.len(),1);
    }
}
