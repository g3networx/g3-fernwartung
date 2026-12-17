import 'dart:async';

/// One pending retry per open session. Never create a new window or retarget
/// a delayed callback to a different session.
class SessionRecovery<T> {
  Timer? _timer;

  void start(T id, bool Function(T) current, void Function(T) immediate,
      void Function(T) delayed) {
    if (_timer != null || !current(id)) return;
    _timer = Timer(const Duration(seconds: 5), () {
      _timer = null;
      if (current(id)) delayed(id);
    });
    immediate(id);
  }

  void reset() {
    _timer?.cancel();
    _timer = null;
  }
}
