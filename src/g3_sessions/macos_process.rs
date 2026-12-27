use std::io::{self, ErrorKind};
use std::os::raw::c_int;

extern "C" {
    fn kill(pid: c_int, signal: c_int) -> c_int;
}

pub(super) fn alive(pid: u32) -> bool {
    if pid == 0 || pid > c_int::MAX as u32 {
        return false;
    }

    // Signal zero checks the process without delivering a signal.
    // PermissionDenied means the process exists but belongs to another user.
    let exists = unsafe { kill(pid as c_int, 0) == 0 };
    exists || io::Error::last_os_error().kind() == ErrorKind::PermissionDenied
}

#[cfg(test)]
mod tests {
    use super::alive;

    #[test]
    fn keeps_the_live_session_owner() {
        assert!(alive(std::process::id()));
    }

    #[test]
    fn rejects_invalid_process_ids() {
        assert!(!alive(0));
        assert!(!alive(u32::MAX));
    }
}
