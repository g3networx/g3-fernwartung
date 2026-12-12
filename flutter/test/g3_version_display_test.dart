import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_hbb/g3_update_check.dart';
void main() {
  test('g3.7 shows its release date in the update notice', () {
    expect(g3VersionLabel('1.5.3-g3.70.20297'), 'g3.7.0 Build 121226');
    expect(g3VersionLabel('1.5.3-g3.70.20297', useBuildNumber: true), 'g3.7.0 Build 20297');
  });

 test('g3.6.2 advances the installed FullClient', () {
  expect(g3ClientVersion, '1.5.0-g3.62.20050');
  expect(g3DisplayVersion, 'g3.6.2 Build 111126');
  expect(g3VersionLabel(g3ClientVersion), g3DisplayVersion);
  expect(g3VersionNewer(g3ClientVersion, '1.5.0-g3.61.20049'), isTrue);
  expect(g3VersionNewer(g3ClientVersion, '1.5.0-g3.62.20049'), isTrue);
  expect(g3VersionNewer(g3ClientVersion, '1.5.0-g3.61.20008'), isTrue);
  expect(g3VersionNewer(g3ClientVersion, '1.5.0-g3.61.20024'), isTrue);
 });
 test('local address book release displays g3.6.1 and upgrades g3.6', () {
  expect(g3VersionLabel('1.5.0-g3.61.20008'), 'g3.6.1 Build 061126');
  expect(g3VersionNewer('1.5.0-g3.61.20008', '1.5.0-g3.60.19994'), isTrue);
 });
 test('new visible format hides internal same-day upgrade counter', () {
  expect(g3VersionLabel('1.5.0-g3.60.19984'), 'g3.6 Build 031126');
  expect(g3VersionLabel('1.5.0-g3.60.19985'), 'g3.6 Build 031126');
  expect(g3VersionNewer('1.5.0-g3.60.19985','1.5.0-g3.60.19984'),isTrue);
  expect(g3VersionNewer('1.5.0-g3.60.19985','1.5.0-g3.50.2'),isTrue);
 });
 test('build date advances and legacy versions retain their label', () {
  expect(g3VersionLabel('1.5.0-g3.60.19992'), 'g3.6 Build 041126');
  expect(g3VersionLabel('1.5.0-g3.50.2'),'1.5.0-g3.50.2');
 });
}
