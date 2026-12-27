import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:package_info_plus/package_info_plus.dart';

import 'g3_update_check.dart';

final _g3ReleaseLabel = g3DisplayVersion.split(' Build ').first;
final _macVersion = _readMacVersion();

String g3MacVersionLabel(String buildNumber) {
  return RegExp(r'^[1-9][0-9]*$').hasMatch(buildNumber)
      ? '$_g3ReleaseLabel Build $buildNumber'
      : _g3ReleaseLabel;
}

Future<String> _readMacVersion() async {
  final info = await PackageInfo.fromPlatform();
  return g3MacVersionLabel(info.buildNumber);
}

class G3InstalledVersionText extends StatelessWidget {
  const G3InstalledVersionText({
    super.key,
    required this.prefix,
    this.style,
    this.textAlign,
  });

  final String prefix;
  final TextStyle? style;
  final TextAlign? textAlign;

  @override
  Widget build(BuildContext context) {
    Text label(String version) => Text('$prefix$version',
        style: style, textAlign: textAlign);
    if (kIsWeb || defaultTargetPlatform != TargetPlatform.macOS) {
      return label(g3DisplayVersion);
    }
    return FutureBuilder<String>(
      future: _macVersion,
      builder: (context, snapshot) => label(snapshot.data ?? _g3ReleaseLabel),
    );
  }
}
