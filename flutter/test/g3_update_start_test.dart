import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:flutter_hbb/g3_update_check.dart';
void main() {
 test('g3.40.1 compares both release and patch numerically', () {
  expect(g3VersionNewer('1.5.0-g3.40.1', '1.5.0-g3.34'), isTrue);
  expect(g3VersionNewer('1.5.0-g3.40.1', '1.5.0-g3.40'), isTrue);
  expect(g3VersionNewer('1.5.0-g3.40.1', '1.5.0-g3.40.1'), isFalse);
  expect(g3VersionNewer('1.5.0-g3.40', '1.5.0-g3.40.1'), isFalse);
  expect(g3VersionNewer('1.5.0-g3.40.10', '1.5.0-g3.40.2'), isTrue);
  expect(g3VersionNewer('1.5.0-g3.41', '1.5.0-g3.40.1'), isTrue);
  expect(g3VersionNewer('1.5.0-g3.40.1-evil', '1.5.0-g3.34'), isFalse);
 });
 test('start check accepts the g3.40.1 release feed', () async {
  expect(await g3AvailableUpdate(current:'1.5.0-g3.34',
   client:MockClient((_) async => http.Response('{"version":"1.5.0-g3.40.1"}',200))),
   '1.5.0-g3.40.1');
 });
 test('new clients compare canonical patch version in a legacy-compatible feed', () async {
  final client=MockClient((_) async => http.Response(
   '{"version":"1.5.0-g3.40","release_version":"1.5.0-g3.40.1"}',200));
  expect(await g3AvailableUpdate(current:'1.5.0-g3.40',client:client),'1.5.0-g3.40.1');
  expect(await g3AvailableUpdate(current:'1.5.0-g3.40.1',client:client),isNull);
 });
 test('start check reports a newer release and never installs', () async {
  var requests = 0;
  final client = MockClient((request) async {
   requests++;
   expect(request.url.toString(), 'https://linx.g3nx.net/client/update-v2.json');
   expect(request.method, 'GET');
   return http.Response('{"version":"1.5.0-g3.27"}', 200);
  });
  expect(await g3AvailableUpdate(current:'1.5.0-g3.24',client:client), '1.5.0-g3.27');
  expect(requests,1);
 });
 test('current, older and malformed versions do not offer an update', () {
  expect(g3VersionNewer('1.5.0-g3.24','1.5.0-g3.24'),false);
  expect(g3VersionNewer('1.5.0-g3.23','1.5.0-g3.24'),false);
  expect(g3VersionNewer('1.5.0-g3.27-evil','1.5.0-g3.24'),false);
 });
 test('unavailable or invalid feed leaves client startup usable', () async {
  expect(await g3AvailableUpdate(client:MockClient((_) async => http.Response('offline',503))),isNull);
  expect(await g3AvailableUpdate(client:MockClient((_) async => http.Response('not json',200))),isNull);
 });
 testWidgets('a valid feed arriving after 24 seconds is accepted', (tester) async {
  final client = MockClient((_) async {
   await Future<void>.delayed(const Duration(seconds: 24));
   return http.Response(
    '{"version":"1.5.3-g3.70","release_version":"1.5.3-g3.70.20234"}', 200);
  });
  addTearDown(client.close);
  final pending = g3AvailableUpdate(current:'1.5.3-g3.70.20233',client:client);
  final checked = expectLater(pending, completion('1.5.3-g3.70.20234'));
  await tester.pump(const Duration(seconds: 24));
  await checked;
 });
 test('g3.33 offers only a strictly newer g3 release', () async {
  for (final version in ['1.5.0-g3.32', '1.5.0-g3.33', '1.5.0-g3.34']) {
   expect(await g3AvailableUpdate(current:'1.5.0-g3.33',
    client:MockClient((_) async => http.Response('{"version":"$version"}',200))),
    version == '1.5.0-g3.34' ? version : isNull);
  }
 });
}
