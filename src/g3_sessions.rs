//! Native admission and durable accounting; independent of connection-manager UI.
use hbb_common::{config::Config, log};
use serde::{Deserialize, Serialize};
use std::{path::PathBuf, sync::{Arc, atomic::{AtomicBool, AtomicU8, Ordering}}, time::{Duration, Instant, SystemTime, UNIX_EPOCH}};

const SESSION_ACTIVE: u8 = 0;
const ADMISSION_EXPIRED: u8 = 1;
const JOURNAL_UNAVAILABLE: u8 = 2;
const JOURNAL_RETRY_WINDOW: Duration = Duration::from_secs(8);
fn now() -> u64 { SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_secs() }
fn folder() -> PathBuf { Config::file().parent().unwrap().join("g3-session-journal") }
#[derive(Clone, Serialize, Deserialize)]
struct Record { event:String, sequence:u64, started:u64, elapsed:u64, closed:bool, interrupted:bool, peer_id:String, kind:String, pid:u32, #[serde(default, skip_serializing_if="Option::is_none")] switch_id:Option<String> }

#[cfg(windows)]
mod windows_journal;
fn store(r:&Record) -> std::io::Result<()> {
    let dir=folder();
    std::fs::create_dir_all(&dir)?;
    let path=dir.join(format!("{}.json",r.event));let tmp=path.with_extension("tmp");
    use std::io::Write;
    let mut f=std::fs::File::create(&tmp)?;
    f.write_all(&serde_json::to_vec(r)?)?;
    f.sync_all()?;
    drop(f);
    replace(&tmp,&path)
}
#[cfg(windows)]
fn replace(a:&std::path::Path,b:&std::path::Path)->std::io::Result<()> {
    use std::os::windows::ffi::OsStrExt;
    #[link(name="kernel32")] extern "system" {fn MoveFileExW(a:*const u16,b:*const u16,flags:u32)->i32;}
    let a:Vec<u16>=a.as_os_str().encode_wide().chain(Some(0)).collect();let b:Vec<u16>=b.as_os_str().encode_wide().chain(Some(0)).collect();
    let mut retries = 4;
    loop {
        if unsafe { MoveFileExW(a.as_ptr(), b.as_ptr(), 9) } != 0 {
            return Ok(());
        }
        let error = std::io::Error::last_os_error();
        // A scanner or reader may briefly hold the file without delete sharing.
        if retries == 0 || !matches!(error.raw_os_error(), Some(5 | 32 | 33)) {
            return Err(error);
        }
        retries -= 1;
        std::thread::sleep(Duration::from_millis(50));
    }
}
#[cfg(not(windows))]
fn replace(a:&std::path::Path,b:&std::path::Path)->std::io::Result<()> {std::fs::rename(a,b)}
#[cfg(windows)]
fn alive(pid:u32)->bool {
    use std::ffi::c_void;
    #[link(name="kernel32")] extern "system" {fn OpenProcess(access:u32,inherit:i32,pid:u32)->*mut c_void;fn WaitForSingleObject(h:*mut c_void,ms:u32)->u32;fn CloseHandle(h:*mut c_void)->i32;fn GetLastError()->u32;}
    unsafe {let h=OpenProcess(0x100000,0,pid);if h.is_null(){return GetLastError()==5;}let state=WaitForSingleObject(h,0);CloseHandle(h);state!=0}
}
#[cfg(not(windows))]
fn alive(pid:u32)->bool {std::path::Path::new(&format!("/proc/{pid}")).exists()}
fn http()->Option<reqwest::blocking::Client> {reqwest::blocking::Client::builder().https_only(true).redirect(reqwest::redirect::Policy::none()).use_rustls_tls().timeout(Duration::from_secs(4)).build().ok()}
fn lease(c:&reqwest::blocking::Client,event:&str,op:&str,key:&str)->Result<bool,()> {
    let r=c.post("https://linx.g3nx.net/client-session").bearer_auth(key).json(&serde_json::json!({"event":event,"operation":op})).send().map_err(|_|())?;
    if r.status().as_u16()==409{return Ok(false)}
    if !r.status().is_success(){return Err(())} Ok(r.json::<serde_json::Value>().map_err(|_|())?["allowed"]==true)
}
fn report(c:&reqwest::blocking::Client,r:&Record,key:&str)->bool {c.post("https://linx.g3nx.net/client-activity").bearer_auth(key).json(r).send().map(|r|r.status().is_success()).unwrap_or(false)}
pub struct Session { event:String, stop:Arc<AtomicBool>, status:Arc<AtomicU8> }
impl Session {
    /// Bind an authenticated direction switch to this exact first-owner chain.
    /// Failure leaves the established desktop connection running.
    pub async fn prepare_switch(&self,uuid:&uuid::Uuid)->bool {
        let key=Config::get_option("g3-activity-token");
        if key.is_empty(){return true;} // Unmanaged legacy sessions have no ledger attribution.
        let c=match reqwest::Client::builder().https_only(true).redirect(reqwest::redirect::Policy::none()).use_rustls_tls().timeout(Duration::from_secs(4)).build(){Ok(c)=>c,Err(_)=>return false};
        match c.post("https://linx.g3nx.net/client-activity/switch").bearer_auth(&key).json(&serde_json::json!({"event":self.event,"switch_id":uuid.simple().to_string()})).send().await {
            Ok(r) if r.status().is_success()=>r.json::<serde_json::Value>().await.map(|v|v["registered"]==true).unwrap_or(false),
            _=>false,
        }
    }
    pub fn failure_reason(&self) -> Option<&'static str> {
        match self.status.load(Ordering::SeqCst) {
            ADMISSION_EXPIRED => Some("Customer session admission expired"),
            JOURNAL_UNAVAILABLE => Some("Session journal unavailable"),
            _ => None,
        }
    }
    pub fn close(&self){self.stop.store(true,Ordering::SeqCst);}
    pub async fn start(peer:String,kind:&str,switch_id:Option<String>)->Result<Self,&'static str> {
        let event=uuid::Uuid::new_v4().simple().to_string();let key=Config::get_option("g3-activity-token");
        if !key.is_empty() {
            let c=reqwest::Client::builder().https_only(true).redirect(reqwest::redirect::Policy::none()).use_rustls_tls().timeout(Duration::from_secs(4)).build().map_err(|_|"Session admission unavailable")?;
            let r=c.post("https://linx.g3nx.net/client-session").bearer_auth(&key).json(&serde_json::json!({"event":event,"operation":"acquire"})).send().await.map_err(|_|"Session admission unavailable")?;
            if r.status().as_u16()==409{return Err("Customer session limit reached")}
            if !r.status().is_success() || r.json::<serde_json::Value>().await.map_err(|_|"Session admission unavailable")?["allowed"]!=true{return Err("Session admission unavailable")}
        }
        let session_event=event.clone();
        let mut r=Record{event,sequence:0,started:now(),elapsed:0,closed:false,interrupted:false,peer_id:peer,kind:kind.to_owned(),pid:std::process::id(),switch_id};
        #[cfg(windows)]
        let mut journal = windows_journal::Journal::create(&folder(), &r).map_err(|error| {
            log::warn!("Initial session journal write failed: {error}");
            "Session journal unavailable"
        })?;
        #[cfg(not(windows))]
        if let Err(error) = store(&r) {
            log::warn!("Initial session journal write failed: {error}");
            return Err("Session journal unavailable");
        }
        let stop=Arc::new(AtomicBool::new(false));let status=Arc::new(AtomicU8::new(SESSION_ACTIVE));let s=stop.clone();let state=status.clone();
        std::thread::spawn(move||{
            let clock=Instant::now();let mut last_ok=Instant::now();let mut last_send=Instant::now()-Duration::from_secs(30);let c=http();
            let mut last_stored = Instant::now();
            let mut journal_warning = false;
            loop {
                r.elapsed=clock.elapsed().as_secs();r.sequence+=1;r.closed=s.load(Ordering::SeqCst);
                #[cfg(windows)]
                let saved = journal.write(&r);
                #[cfg(not(windows))]
                let saved = store(&r);
                match saved {
                    Ok(()) => {
                        last_stored = Instant::now();
                        journal_warning = false;
                    }
                    Err(error) => {
                        if !journal_warning {
                            log::warn!("Session journal write failed: {error}");
                            journal_warning = true;
                        }
                        if !r.closed && last_stored.elapsed() >= JOURNAL_RETRY_WINDOW {
                            let _ = state.compare_exchange(SESSION_ACTIVE, JOURNAL_UNAVAILABLE, Ordering::SeqCst, Ordering::SeqCst);
                        }
                    }
                }
                let key=Config::get_option("g3-activity-token");
                if let Some(c)=c.as_ref(){if !key.is_empty() && (r.closed || last_send.elapsed()>=Duration::from_secs(20)) {
                    last_send=Instant::now();
                    if r.closed {let _=lease(c,&r.event,"end",&key);} else {match lease(c,&r.event,"pulse",&key){Ok(true)=>last_ok=Instant::now(),Ok(false)=>{state.store(ADMISSION_EXPIRED,Ordering::SeqCst);},Err(_)=>{if last_ok.elapsed()>=Duration::from_secs(75){state.store(ADMISSION_EXPIRED,Ordering::SeqCst);}}}}
                    if report(c,&r,&key) && r.closed {
                        #[cfg(windows)]
                        let _ = std::fs::remove_file(&journal.path);
                        #[cfg(not(windows))]
                        let _ = std::fs::remove_file(folder().join(format!("{}.json",r.event)));
                    }
                }}
                if r.closed{break;}std::thread::sleep(Duration::from_secs(1));
            }
        });
        Ok(Self{event:session_event,stop,status})
    }
}
impl Drop for Session {fn drop(&mut self){self.close();}}
pub fn recovery() {
    static ONCE:std::sync::Once=std::sync::Once::new();
    ONCE.call_once(||{std::thread::spawn(||loop{
        if let Some(c)=http(){let key=Config::get_option("g3-activity-token");if !key.is_empty(){
            if let Ok(files)=std::fs::read_dir(folder()){for file in files.flatten(){let path=file.path();
                let extension = path.extension().and_then(|x|x.to_str());
                let record = match extension {
                    Some("json") => std::fs::read(&path).ok().and_then(|b|serde_json::from_slice(&b).ok()),
                    #[cfg(windows)]
                    Some("g3j") => windows_journal::Journal::read(&path),
                    _ => None,
                };
                let Some(mut r): Option<Record> = record else { continue; };
                if !r.closed && alive(r.pid){continue;}
                if !r.closed {
                    r.closed=true;r.interrupted=true;r.sequence+=1;
                    let saved = match extension {
                        #[cfg(windows)]
                        Some("g3j") => windows_journal::Journal::finish_recovery(&path, &r),
                        _ => store(&r),
                    };
                    if saved.is_err(){continue;}
                }
                let _=lease(&c,&r.event,"end",&key);if report(&c,&r,&key){let _=std::fs::remove_file(path);}
            }}
        }}std::thread::sleep(Duration::from_secs(30));
    });});
}

#[cfg(all(test, windows))]
#[test]
fn replaces_journal_after_short_delete_sharing_conflict() {
    use std::{fs, os::windows::fs::OpenOptionsExt, sync::mpsc::channel};

    let dir = std::env::temp_dir().join(format!("opslinx-journal-{}", uuid::Uuid::new_v4()));
    fs::create_dir(&dir).unwrap();
    let current = dir.join("session.json");
    let pending = dir.join("session.tmp");
    fs::write(&current, b"old").unwrap();
    fs::write(&pending, b"new").unwrap();
    let guard = fs::OpenOptions::new()
        .read(true)
        .share_mode(1) // FILE_SHARE_READ, without FILE_SHARE_DELETE
        .open(&current)
        .unwrap();
    let (release, locked) = channel();
    let unlock = std::thread::spawn(move || {
        locked.recv().unwrap();
        std::thread::sleep(Duration::from_millis(90));
        drop(guard);
    });
    release.send(()).unwrap();
    let result = replace(&pending, &current);
    unlock.join().unwrap();
    result.unwrap();
    let contents = fs::read(&current).unwrap();
    fs::remove_file(current).unwrap();
    fs::remove_dir(dir).unwrap();
    assert_eq!(contents, b"new");
}
