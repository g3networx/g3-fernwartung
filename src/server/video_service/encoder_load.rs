use std::time::{Duration, Instant};

#[derive(Default)]
pub(super) struct EncoderLoad {
    reduced: bool,
    window_start: Option<Instant>,
    samples: u32,
    slow_frames: u32,
    comfortable_frames: u32,
    consecutive_windows: u8,
}

impl EncoderLoad {
    pub(super) fn observe(
        &mut self,
        enabled: bool,
        now: Instant,
        encode_time: Duration,
        frame_budget: Duration,
        input_active: bool,
    ) -> Option<bool> {
        if !enabled {
            let was_reduced = self.reduced;
            *self = Self::default();
            return was_reduced.then_some(false);
        }

        let started = *self.window_start.get_or_insert(now);
        let elapsed = now.duration_since(started);
        // Sparse screen updates are not evidence of sustained load or recovery.
        if elapsed > Duration::from_secs(2) {
            self.consecutive_windows = 0;
            self.reset_window(now);
            return None;
        }

        self.samples += 1;
        self.slow_frames += u32::from(encode_time >= frame_budget * 3 / 4);
        self.comfortable_frames += u32::from(encode_time <= frame_budget / 2);
        if elapsed < Duration::from_secs(1) || self.samples < 8 {
            return None;
        }

        let sustained_change = if self.reduced {
            self.comfortable_frames * 10 >= self.samples * 9
        } else {
            self.slow_frames * 3 >= self.samples
        };
        self.reset_window(now);
        if !sustained_change {
            self.consecutive_windows = 0;
            return None;
        }

        let required = if self.reduced { 8 } else { 2 };
        self.consecutive_windows = (self.consecutive_windows + 1).min(required);
        // Keep the cheaper preset while the user is interacting. An increase
        // in encoder work can wait for a break without interrupting playback.
        if self.consecutive_windows < required || (self.reduced && input_active) {
            return None;
        }
        self.consecutive_windows = 0;
        self.reduced = !self.reduced;
        Some(self.reduced)
    }

    fn reset_window(&mut self, now: Instant) {
        self.window_start = Some(now);
        self.samples = 0;
        self.slow_frames = 0;
        self.comfortable_frames = 0;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample(load: &mut EncoderLoad, ms: &[u64], start: &mut Instant) -> Vec<bool> {
        ms.iter()
            .filter_map(|&ms| {
                let result = load.observe(
                    true,
                    *start,
                    Duration::from_millis(ms),
                    Duration::from_millis(40),
                    false,
                );
                *start += Duration::from_millis(100);
                result
            })
            .collect()
    }

    #[test]
    fn tolerates_spikes_and_recovers_gradually_after_sustained_load() {
        let mut load = EncoderLoad::default();
        let mut now = Instant::now();
        let mut mostly_fast = [8; 21];
        mostly_fast[4] = 100;
        mostly_fast[14] = 100;
        assert!(sample(&mut load, &mostly_fast, &mut now).is_empty());
        assert_eq!(sample(&mut load, &[34; 20], &mut now), [true]);
        assert!(sample(&mut load, &[8; 70], &mut now).is_empty());
        assert_eq!(sample(&mut load, &[8; 10], &mut now), [false]);
    }

    #[test]
    fn idle_and_manual_quality_do_not_drive_adaptation() {
        let mut load = EncoderLoad::default();
        let mut now = Instant::now();
        assert!(sample(&mut load, &[34; 11], &mut now).is_empty());
        now += Duration::from_secs(10);
        assert!(sample(&mut load, &[34; 11], &mut now).is_empty());
        assert_eq!(sample(&mut load, &[34; 10], &mut now), [true]);
        assert_eq!(
            load.observe(false, now, Duration::ZERO, Duration::ZERO, true),
            Some(false)
        );
        assert!(sample(&mut load, &[34; 11], &mut now).is_empty());
    }

    #[test]
    fn keeps_the_reduced_preset_during_input_even_after_recovery() {
        let mut load = EncoderLoad::default();
        let mut now = Instant::now();
        assert_eq!(sample(&mut load, &[34; 21], &mut now), [true]);
        for _ in 0..100 {
            assert_eq!(
                load.observe(true, now, Duration::from_millis(8), Duration::from_millis(40), true),
                None
            );
            now += Duration::from_millis(100);
        }
        assert_eq!(sample(&mut load, &[8; 10], &mut now), [false]);
    }
}
