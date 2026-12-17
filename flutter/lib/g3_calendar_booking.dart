// Same current-user session as the address book. No credentials in the
// Outlook process, command line, output or calendar item.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:http/io_client.dart';
import 'g3_addressbook_api.dart';
import 'g3_addressbook_credentials.dart';

Future<void> main(List<String> args) async {
  final http = HttpClient()..connectionTimeout = const Duration(seconds: 6);
  http.connectionFactory = (uri, proxy, port) async {
    if (uri.scheme != 'https' ||
        uri.host != 'linx.g3nx.net' ||
        uri.port != 443 ||
        proxy != null) {
      throw const FormatException();
    }
    final ips = await InternetAddress.lookup(uri.host);
    final first = ips.firstWhere((ip) => ip.type == InternetAddressType.IPv4,
        orElse: () => ips.first);
    final tcp = await Socket.startConnect(first, uri.port);
    final tls = tcp.socket.then((socket) async {
      try {
        return await SecureSocket.secure(socket, host: uri.host)
            .timeout(const Duration(seconds: 5));
      } catch (_) {
        socket.destroy();
        rethrow;
      }
    });
    return ConnectionTask.fromSocket(tls, tcp.cancel);
  };
  final api = G3AddressBookApi(client: IOClient(http));
  try {
    api.token = await G3AddressBookCredentials().read();
    if (api.token == null) throw G3AddressBookExpired();
    if (args.length == 1 && args.first == 'customers') {
      final result = await api.request('vas/customers');
      stdout.write(jsonEncode(result['customers']));
    } else if (args.length == 5 &&
        args[0] == 'reserve' &&
        RegExp(r'^[a-f0-9]{32}$').hasMatch(args[4])) {
      final result = await api.request('calendar/reserve', body: {
        'customer': int.parse(args[1]),
        'start': int.parse(args[2]),
        'end': int.parse(args[3]),
        'request_id': args[4],
      });
      if (!RegExp(r'^[0-9]{10}$').hasMatch(result['code'] as String)) {
        throw const FormatException();
      }
      stdout.write(jsonEncode({'code': result['code']}));
    } else {
      exitCode = 2;
    }
  } on G3AddressBookExpired {
    exitCode = 3;
  } on G3AddressBookRequestError catch (e) {
    exitCode = const {400: 7, 403: 4, 404: 8, 409: 9, 429: 10, 503: 11}[e.status] ?? 5;
  } on TimeoutException {
    exitCode = 12;
  } on TlsException {
    exitCode = 13;
  } on FormatException {
    exitCode = 14;
  } on SocketException {
    exitCode = 15;
  } catch (error) {
    stderr.writeln(error.runtimeType);
    exitCode = 6;
  } finally {
    api.close();
  }
}
