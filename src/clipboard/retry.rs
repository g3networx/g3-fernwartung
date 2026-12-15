use std::time::Duration;

// Other Windows applications can hold the clipboard while rendering data.
// Retry a fresh read, never a cached payload. No delay after the final attempt.
#[cfg(windows)]
const DELAYS_MS: &[u64] = &[10, 20, 35, 55, 80, 100, 120];
#[cfg(not(windows))]
const DELAYS_MS: &[u64] = &[33, 33];

pub(super) fn read<T, E>(
    mut attempt: impl FnMut() -> Result<T, E>,
    occupied: impl Fn(&E) -> bool,
    mut wait: impl FnMut(Duration),
) -> Result<T, E> {
    for &ms in DELAYS_MS {
        match attempt() {
            Err(error) if occupied(&error) => wait(Duration::from_millis(ms)),
            result => return result,
        }
    }
    attempt()
}

#[cfg(all(test, windows))]
mod tests {
    use super::*;
    #[test]
    fn normal_read_and_permanent_errors_do_not_wait() {
        for result in [Ok(1), Err(2)] {
            assert_eq!(read(|| result, |e| *e == 1, |_| panic!()), result);
        }
    }
    #[test]
    fn transient_lock_recovers_after_three_misses() {
        let mut attempts = 0;
        let mut elapsed = Duration::ZERO;
        let result = read(
            || {
                attempts += 1;
                if attempts < 5 {
                    Err(1)
                } else {
                    Ok(attempts)
                }
            },
            |e| *e == 1,
            |d| elapsed += d,
        );
        assert_eq!(result, Ok(5));
        assert_eq!(elapsed.as_millis(), 120);
    }
    #[test]
    fn occupied_is_bounded() {
        let mut elapsed = Duration::ZERO;
        let mut attempts = 0;
        let result = read(
            || {
                attempts += 1;
                Err::<(), _>(1)
            },
            |_| true,
            |d| elapsed += d,
        );
        assert_eq!(result, Err(1));
        assert_eq!(attempts, 8);
        assert_eq!(elapsed.as_millis(), 420);
    }
}
