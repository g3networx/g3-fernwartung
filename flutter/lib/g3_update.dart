import 'dart:convert';
import 'dart:io';
import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:flutter_hbb/g3_enrollment.dart';
import 'package:flutter_hbb/models/platform_model.dart';
import 'g3_update_paths.dart';
import 'g3_update_metadata.dart';

import 'g3_update_check.dart';
export 'g3_update_check.dart';

bool _updateDialogOpen = false;

Future<void> showG3Update(BuildContext context) async {
  if (_updateDialogOpen) return;
  _updateDialogOpen = true;
  try {
    await showDialog<void>(
        context: context, builder: (_) => const _G3UpdateDialog());
  } finally {
    _updateDialogOpen = false;
  }
}

class _G3UpdateDialog extends StatefulWidget {
  const _G3UpdateDialog();
  @override
  State<_G3UpdateDialog> createState() => _G3UpdateState();
}

class _G3UpdateState extends State<_G3UpdateDialog> {
  String message = 'Versionsstand wird geprüft …';
  bool busy = true;
  Map<String, dynamic>? release;
  @override
  void initState() {
    super.initState();
    check();
  }

  Future<void> check() async {
    if (!kIsWeb && Platform.isMacOS) {
      await checkMac();
      return;
    }
    try {
      final r = await http
          .get(Uri.https('linx.g3nx.net', '/client/update-v2.json'))
          .timeout(const Duration(seconds: 15));
      if (r.statusCode != 200) throw Exception();
      final data = jsonDecode(r.body) as Map<String, dynamic>;
      final version = data['release_version'] ?? data['version'];
      if (version is! String || !g3VersionIsValid(version)) throw Exception();
      data['version'] = version;
      if (mounted)
        setState(() {
          release = g3VersionNewer(data['version'], g3ClientVersion) ? data : null;
          message = release == null
              ? 'Dieser Client ist aktuell ($g3DisplayVersion).'
              : 'Version ${g3VersionLabel(data['version'])} ist verfügbar. Laufende Fernwartungen verhindern die Installation. Der Client bleibt bis zur sicheren Übergabe aktiv. Auf dem Zielgerät wird dessen eigener Client aktualisiert; diese Funktion aktualisiert diesen Rechner.';
          busy = false;
        });
    } catch (_) {
      if (mounted)
        setState(() {
          message =
              'Updateprüfung derzeit nicht möglich. Bitte später erneut versuchen.';
          busy = false;
        });
    }
  }

  Future<void> checkMac() async {
    try {
      final result = jsonDecode(await bind.mainGetCommon(
          key: 'opslinx-macos-check-update')) as Map<String, dynamic>;
      if (!mounted) return;
      setState(() {
        final version = result['version'];
        release = version is String ? {'version': version} : null;
        message = result['error'] as String? ?? (version is String
            ? 'Build ${version.split('.').last} ist verfügbar.'
            : 'Dieser macOS-Client ist aktuell.');
        busy = false;
      });
    } catch (_) {
      if (mounted) setState(() {
        message = 'macOS-Updateprüfung derzeit nicht möglich.';
        busy = false;
      });
    }
  }

  Future<void> installMac(String version) async {
    setState(() {
      busy = true;
      message = 'macOS-Update wird heruntergeladen und geprüft …';
    });
    String? error;
    try {
      final result = jsonDecode(await bind.mainGetCommon(
          key: 'opslinx-macos-install-update:$version')) as Map<String, dynamic>;
      error = result['error'] as String?;
    } catch (_) {
      error = 'Das macOS-Update konnte nicht installiert werden.';
    }
    if (mounted) setState(() {
      message = error ?? 'OpsLinX wird mit dem neuen Build gestartet.';
      busy = error == null;
    });
  }

  Future<void> update() async {
    if (busy || release == null) return;
    if (!kIsWeb && Platform.isMacOS) {
      await installMac(release!['version'] as String);
      return;
    }
    if (g3IsAdhoc()) {
      setState(() => message = 'Bitte die neue Soforthilfe separat herunterladen und erst nach Ende aller Fernwartungen öffnen. Dieser Client bleibt aktiv.');
      return;
    }
    setState(() {
      busy = true;
      message = 'Update wird heruntergeladen und geprüft …';
    });
    try {
      final variant = bind.mainGetAppNameSync()=='g3Host'?'host':'windows';
      final kind = g3IsAdhoc() ? 'adhoc' : variant;
      final item = release![kind] as Map<String, dynamic>;
      final expected = item['sha256'] as String;
      final size = item['size'] as int;
      final name = item['file'] as String;
      if (!g3UpdateArtifactMetadataIsValid(
          sha256: expected, size: size, filename: name)) throw Exception();
      final r = await http
          .get(Uri.https('linx.g3nx.net', '/client/download/$kind'))
          .timeout(const Duration(minutes: 3));
      if (r.statusCode != 200 ||
          r.bodyBytes.length != size ||
          sha256.convert(r.bodyBytes).toString() != expected) throw Exception();
      final folder = await g3UpdateDownloadDirectory();
      final file = File('${folder.path}${Platform.pathSeparator}$name');
      await file.writeAsBytes(r.bodyBytes, flush: true);
      if (!name.endsWith('.exe')) throw Exception();
      final signature = r.headers['x-opslinx-signature'];
      if (signature == null || signature.length > 5464) {
        throw const FormatException('Missing or oversized OpsLinX package signature.');
      }
      final proof = File('${file.path}.p7s');
      await proof.writeAsBytes(base64Decode(signature), flush: true);
      final executableDir = File(Platform.resolvedExecutable).parent.path;
      final verifier = '$executableDir${Platform.pathSeparator}verify-opslinx-package.exe';
      final verification = await Process.run(verifier, [file.path, name, proof.path]);
      if (verification.exitCode != 0) {
        throw const FormatException('Invalid OpsLinX package signature.');
      }
      if (mounted) {
        setState(() {
          message = 'Das Installationsprogramm prüft laufende Sitzungen. Bei einer laufenden Fernwartung bleibt dieser Client unverändert aktiv.';
        });
      }
      final installer = await Process.run(
          file.path, ['--g3-wait-pid', pid.toString()]);
      if (mounted) {
        setState(() {
          busy = false;
          message = installer.exitCode == 1618
              ? 'Ein OpsLinX-Installationsprogramm läuft bereits.'
              : 'Das Installationsprogramm wurde geschlossen. Prüfen Sie den Versionsstand vor einem erneuten Start.';
        });
      }
    } catch (_) {
      if (mounted)
        setState(() {
          busy = false;
          message =
              'Update konnte nicht sicher geprüft oder gestartet werden. Der bisherige Client bleibt aktiv.';
        });
    }
  }

  @override
  Widget build(BuildContext context) => PopScope(
        canPop: !busy,
        child: AlertDialog(
          title: const Text('g3 Client aktualisieren'),
          content: SizedBox(width: 440, child: Text(message)),
          actions: [
            TextButton(
                onPressed: busy ? null : () => Navigator.of(context).pop(),
                child: const Text('Schließen')),
            if (release != null)
              FilledButton(
                  onPressed: busy ? null : update,
                  child: const Text('Update herunterladen und starten'))
          ]),
      );
}
