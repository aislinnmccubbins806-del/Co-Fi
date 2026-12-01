//! Windows Job Object ownership for a future command runner.
//!
//! Assign only a trusted, waiting worker before sending it a command. This
//! module does not start a process or grant permission to execute a command.
use std::ffi::c_void;
use std::io;
use std::mem::{size_of, zeroed};
use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
use std::process::Child;
use std::ptr;

type Handle = *mut c_void;
const JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: u32 = 0x0000_2000;
const JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS: i32 = 9;
pub(crate) const TERMINATED_EXIT_CODE: u32 = 0xC0FA_0001;

#[repr(C)]
struct BasicLimitInformation {
    per_process_user_time_limit: i64,
    per_job_user_time_limit: i64,
    limit_flags: u32,
    minimum_working_set_size: usize,
    maximum_working_set_size: usize,
    active_process_limit: u32,
    affinity: usize,
    priority_class: u32,
    scheduling_class: u32,
}

#[repr(C)]
struct IoCounters {
    read_operation_count: u64,
    write_operation_count: u64,
    other_operation_count: u64,
    read_transfer_count: u64,
    write_transfer_count: u64,
    other_transfer_count: u64,
}

#[repr(C)]
struct ExtendedLimitInformation {
    basic: BasicLimitInformation,
    io: IoCounters,
    process_memory_limit: usize,
    job_memory_limit: usize,
    peak_process_memory_used: usize,
    peak_job_memory_used: usize,
}

#[link(name = "kernel32")]
extern "system" {
    fn CreateJobObjectW(attributes: *const c_void, name: *const u16) -> Handle;
    fn SetInformationJobObject(job: Handle, class: i32, info: *const c_void, length: u32) -> i32;
    fn AssignProcessToJobObject(job: Handle, process: Handle) -> i32;
    fn TerminateJobObject(job: Handle, exit_code: u32) -> i32;
    fn GetCurrentProcess() -> Handle;
}

/// Closing this handle asks Windows to terminate every process in the job.
pub struct WindowsJob { handle: OwnedHandle }

impl WindowsJob {
    pub fn new() -> io::Result<Self> {
        // SAFETY: Null arguments request an unnamed job with default security.
        let raw = unsafe { CreateJobObjectW(ptr::null(), ptr::null()) };
        if raw.is_null() { return Err(io::Error::last_os_error()); }
        // SAFETY: CreateJobObjectW returned a new owned Windows handle.
        let handle = unsafe { OwnedHandle::from_raw_handle(raw) };
        // SAFETY: The Windows structure is plain integer data; all-zero is valid.
        let mut limits: ExtendedLimitInformation = unsafe { zeroed() };
        limits.basic.limit_flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        // SAFETY: The pointer and length describe the live, correctly laid-out structure.
        let ok = unsafe {
            SetInformationJobObject(handle.as_raw_handle(), JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
                                    (&limits as *const ExtendedLimitInformation).cast(),
                                    size_of::<ExtendedLimitInformation>() as u32)
        };
        if ok == 0 { return Err(io::Error::last_os_error()); }
        Ok(Self { handle })
    }

    /// Call before releasing the trusted worker to spawn the requested command.
    pub fn assign_waiting_worker(&self, worker: &Child) -> io::Result<()> {
        // SAFETY: Both handles are live and owned by their respective objects.
        if unsafe { AssignProcessToJobObject(self.handle.as_raw_handle(), worker.as_raw_handle()) } == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(())
    }

    /// Assign this trusted service before it starts any provider descendants.
    /// The service must retain the job handle until it is ready to exit.
    pub fn assign_current_process(&self) -> io::Result<()> {
        // SAFETY: The current-process pseudo-handle and owned job are valid here.
        if unsafe { AssignProcessToJobObject(self.handle.as_raw_handle(), GetCurrentProcess()) } == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(())
    }

    pub fn terminate(&self) -> io::Result<()> {
        // SAFETY: The job handle remains live for the duration of the call.
        if unsafe { TerminateJobObject(self.handle.as_raw_handle(), TERMINATED_EXIT_CODE) } == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{BufRead, BufReader, Write};
    use std::process::{Command, Stdio};
    use std::time::{Duration, SystemTime, UNIX_EPOCH};

    #[test]
    fn closing_job_stops_waiting_worker_and_its_child() {
        let unique = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
        let marker = std::env::temp_dir().join(format!("cofai-job-{}-{unique}", std::process::id()));
        let python = r#"import subprocess,sys,time
sys.stdin.readline()
subprocess.Popen([sys.executable,'-c','import pathlib,sys,time; time.sleep(2); pathlib.Path(sys.argv[1]).write_text("escaped")',sys.argv[1]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print('child started',flush=True)
time.sleep(30)
"#;
        let mut worker = Command::new("python").args(["-u", "-c", python]).arg(&marker)
            .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn().unwrap();
        let result = (|| -> io::Result<()> {
            let job = WindowsJob::new()?;
            job.assign_waiting_worker(&worker)?;
            let mut output = BufReader::new(worker.stdout.take().unwrap());
            worker.stdin.take().unwrap().write_all(b"start\n")?;
            let mut line = String::new();
            output.read_line(&mut line)?;
            if !line.contains("child started") { return Err(io::Error::other("worker did not start child")); }
            drop(job);
            worker.wait()?;
            std::thread::sleep(Duration::from_millis(2300));
            if marker.exists() { return Err(io::Error::other("child survived job closure")); }
            Ok(())
        })();
        // Always stop the benign test worker if assigning the job failed.
        let _ = worker.kill();
        let _ = worker.wait();
        if marker.exists() { let _ = std::fs::remove_file(&marker); }
        result.unwrap();
    }
}
