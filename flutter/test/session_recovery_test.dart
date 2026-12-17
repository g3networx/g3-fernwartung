import 'package:flutter/material.dart';
import 'package:flutter_hbb/models/session_recovery.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('a retry keeps the original session view and ID', (tester) async {
    final recovery = SessionRecovery<int>();
    final view = GlobalKey();
    final calls = <int>[];
    final frame = ValueNotifier<String>('connected');
    await tester.pumpWidget(MaterialApp(
        home: ValueListenableBuilder<String>(
            key: view,
            valueListenable: frame,
            builder: (_, state, __) => Text(state))));
    final original = view.currentState;
    expect(original, isNotNull);
    for (var n = 0; n < 2; n++) {
      recovery.start(17, (id) => id == 17, calls.add, (id) {
        calls.add(id);
        frame.value = 'recovered';
      });
    }
    expect(calls, [17]);
    await tester.pump(const Duration(seconds: 5));
    expect(calls, [17, 17]);
    expect(view.currentState, same(original));
    expect(find.text('recovered'), findsOneWidget);
    expect(find.byType(AlertDialog), findsNothing);
    frame.dispose();
  });

  testWidgets('closed, replaced and recovered sessions cancel stale retries',
      (tester) async {
    final recovery = SessionRecovery<int>();
    final calls = <int>[];
    int? active = 17;
    void start() => recovery.start(17, (id) => id == active, calls.add, calls.add);
    start();
    active = null;
    await tester.pump(const Duration(seconds: 5));
    start();
    active = 17;
    start();
    active = 23;
    await tester.pump(const Duration(seconds: 5));
    active = 17;
    start();
    recovery.reset();
    await tester.pump(const Duration(seconds: 5));
    expect(calls, [17, 17, 17]);
  });
}
