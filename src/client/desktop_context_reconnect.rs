use std::{
    io::{Error, ErrorKind},
    time::{Duration, Instant},
};

// Older stream adapters can erase the original error kind. Only unwrap
// known prefixes, never classify arbitrary protocol or TLS errors as resets.
pub(super) fn websocket_reset(text: &str) -> bool {
    let mut reason = text.trim();
    while let Some(rest) = reason.strip_prefix("WebSocket protocol error:") {
        reason = rest.trim_start();
    }
    reason.eq_ignore_ascii_case("Connection reset without closing handshake")
}

pub(super) fn transport_error_kind(error: &Error) -> ErrorKind {
    if error.kind() == ErrorKind::Other && websocket_reset(&error.to_string()) {
        return ErrorKind::ConnectionReset;
    }
    error.kind()
}

pub(super) fn diagnostic(kind: ErrorKind, reason: &str) -> Option<&'static str> {
    match kind {
        ErrorKind::ConnectionReset if websocket_reset(reason) => Some(
            "[OLX-WS-01] Die WebSocket-Verbindung endete ohne Abschlussmeldung. Bitte erneut verbinden."),
        ErrorKind::ConnectionReset => Some(
            "[OLX-NET-01] Die Netzwerkverbindung wurde zurückgesetzt. Bitte erneut verbinden."),
        ErrorKind::ConnectionAborted | ErrorKind::UnexpectedEof | ErrorKind::BrokenPipe => Some(
            "[OLX-NET-02] Der Datenstrom wurde unterbrochen. Bitte erneut verbinden."),
        ErrorKind::TimedOut => Some(
            "[OLX-NET-03] Die Gegenstelle hat nicht rechtzeitig geantwortet. Bitte die Verbindung prüfen."),
        _ => None,
    }
}

// Windows may move between the sign-in, RDP and console desktops in several
// steps, each of which can restart the capture process and close the socket.
const GRACE_PERIOD: Duration = Duration::from_secs(45);
const RETRY_INTERVAL: Duration = Duration::from_secs(90);

#[derive(Default)]
pub(super) struct DesktopContextReconnect {
    started_at: Option<Instant>,
}

impl DesktopContextReconnect {
    pub(super) fn should_retry(
        &mut self,
        now: Instant,
        authenticated_desktop: bool,
        error: Option<ErrorKind>,
    ) -> bool {
        if !is_transport_close(error) {
            return false;
        }
        if self.active(now) {
            return true;
        }
        if !authenticated_desktop {
            return false;
        }
        if let Some(started_at) = self.started_at {
            if now.duration_since(started_at) < RETRY_INTERVAL {
                return false;
            }
        }
        self.started_at = Some(now);
        true
    }

    pub(super) fn active(&self, now: Instant) -> bool {
        self.started_at
            .map_or(false, |start| now.duration_since(start) < GRACE_PERIOD)
    }
}

fn is_transport_close(error: Option<ErrorKind>) -> bool {
    matches!(
        error,
        None | Some(
            ErrorKind::ConnectionReset
                | ErrorKind::ConnectionAborted
                | ErrorKind::BrokenPipe
                | ErrorKind::UnexpectedEof
                | ErrorKind::TimedOut
        )
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn wrapped_resets_and_native_reset_have_distinct_messages() {
        for prefix in ["", "WebSocket protocol error: ", "WebSocket protocol error: WebSocket protocol error: "] {
            let raw = format!("{prefix}Connection reset without closing handshake");
            let kind = transport_error_kind(&Error::other(raw.clone()));
            assert_eq!(kind, ErrorKind::ConnectionReset);
            assert!(diagnostic(kind, &raw).unwrap().contains("OLX-WS-01"));
        }
        assert!(diagnostic(ErrorKind::ConnectionReset, "10054").unwrap().contains("OLX-NET-01"));
        for raw in ["Handshake not finished", "Invalid certificate", "invalid: Connection reset without closing handshake"] {
            assert_eq!(transport_error_kind(&Error::other(raw.to_owned())), ErrorKind::Other);
        }
        assert_eq!(transport_error_kind(&Error::new(ErrorKind::PermissionDenied, "Connection reset without closing handshake")), ErrorKind::PermissionDenied);
    }

    #[test]
    fn timeout_is_bounded_and_requires_an_authenticated_session() {
        let mut r = DesktopContextReconnect::default();
        let start = Instant::now();
        assert!(!r.should_retry(start,false,Some(ErrorKind::TimedOut)));
        assert!(r.should_retry(start,true,Some(ErrorKind::TimedOut)));
        assert!(!r.should_retry(start+GRACE_PERIOD,true,Some(ErrorKind::TimedOut)));
    }

    #[test]
    fn websocket_abrupt_close_uses_the_bounded_reconnect_window() {
        let reset = Error::other(
            "WebSocket protocol error: WebSocket protocol error: Connection reset without closing handshake",
        );
        let bad_handshake = Error::other(
            "WebSocket protocol error: WebSocket protocol error: Handshake not finished",
        );
        let start = Instant::now();
        let mut retry = DesktopContextReconnect::default();
        assert!(!retry.should_retry(start, false, Some(transport_error_kind(&reset))));
        assert!(!retry.should_retry(start, true, Some(transport_error_kind(&bad_handshake))));
        assert!(retry.should_retry(start, true, Some(transport_error_kind(&reset))));
        assert!(!retry.should_retry(start + GRACE_PERIOD, true, Some(transport_error_kind(&reset))));
    }

    #[test]
    fn retry_window_is_bounded_even_if_the_peer_keeps_dropping() {
        let mut retry = DesktopContextReconnect::default();
        let start = Instant::now();
        assert!(!retry.active(start));
        assert!(retry.should_retry(start, true, Some(ErrorKind::ConnectionReset)));
        assert!(retry.should_retry(start + Duration::from_secs(20), true, None));
        assert!(retry.should_retry(start + GRACE_PERIOD - Duration::from_secs(1), false, None));
        assert!(!retry.should_retry(start + GRACE_PERIOD, true, None));
        assert!(retry.should_retry(start + RETRY_INTERVAL, true, None));
    }

    #[test]
    fn a_retry_round_can_recover_before_its_first_frame() {
        let mut retry = DesktopContextReconnect::default();
        let start = Instant::now();
        assert!(!retry.should_retry(start, false, None));
        assert!(!retry.should_retry(start, true, Some(ErrorKind::PermissionDenied)));
        assert!(retry.should_retry(start, true, Some(ErrorKind::ConnectionReset)));
        assert!(retry.should_retry(start + Duration::from_secs(3), false, None));
        assert!(!retry.should_retry(start + Duration::from_secs(4), false, Some(ErrorKind::PermissionDenied)));
        assert!(!retry.should_retry(start + RETRY_INTERVAL, false, None));
    }
}
