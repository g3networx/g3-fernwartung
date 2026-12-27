import 'package:flutter_hbb/g3_installed_version.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('shows the installed macOS build number without converting it to a date', () {
    expect(g3MacVersionLabel('20061'), 'g3.6.2 Build 20061');
    expect(g3MacVersionLabel('20062'), 'g3.6.2 Build 20062');
  });

  test('omits the build number if the macOS bundle did not provide one', () {
    expect(g3MacVersionLabel(''), 'g3.6.2');
    expect(g3MacVersionLabel('0'), 'g3.6.2');
  });
}
