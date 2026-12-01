/// Public API address configured at build time. Never put secrets here.
const _configuredBase = String.fromEnvironment('API_BASE_URL');
const localDemoBuild = bool.fromEnvironment('LOCAL_DEMO');
const _developmentBuild =
    !bool.fromEnvironment('dart.vm.product') &&
    !bool.fromEnvironment('dart.vm.profile');

Uri validateApiBase(String value, {required bool allowLocal}) {
  final uri = Uri.parse(value);
  final local =
      uri.scheme == 'http' &&
      const ['10.0.2.2', '127.0.0.1', 'localhost'].contains(uri.host);
  if (uri.host.isEmpty ||
      uri.userInfo.isNotEmpty ||
      uri.hasQuery ||
      uri.hasFragment ||
      (uri.path.isNotEmpty && uri.path != '/') ||
      (uri.scheme != 'https' && !(allowLocal && local))) {
    throw const FormatException('Invalid API configuration');
  }
  return uri;
}

Uri validateLocalDemoOrigin(String value) {
  final uri = validateApiBase(value, allowLocal: true);
  if (uri.scheme != 'http' ||
      !const ['127.0.0.1', 'localhost'].contains(uri.host) ||
      !uri.hasPort ||
      uri.port < 1024 ||
      uri.port > 65535 ||
      uri.path.isNotEmpty) {
    throw const FormatException(
      'Local demonstration requires a loopback web origin',
    );
  }
  return uri;
}

Uri _resolveBase() {
  if (localDemoBuild) {
    try {
      return validateLocalDemoOrigin(Uri.base.origin);
    } on FormatException {
      rethrow;
    } on StateError {
      throw const FormatException(
        'The local demonstration runs in a loopback browser',
      );
    }
  }
  return validateApiBase(
    _configuredBase.isNotEmpty
        ? _configuredBase
        : (_developmentBuild ? 'https://club-ayuwn.onrender.com' : ''),
    allowLocal: _developmentBuild,
  );
}

final Uri _base = _resolveBase();

Uri apiUri(String path) {
  final relative = Uri.parse(path);
  if (!path.startsWith('/') ||
      path.startsWith('//') ||
      relative.hasScheme ||
      relative.hasAuthority ||
      relative.hasFragment) {
    throw const FormatException('Invalid API path');
  }
  return _base.resolveUri(relative);
}
