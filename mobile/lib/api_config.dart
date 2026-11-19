/// Public API address configured at build time. Never put secrets here.
const _configuredBase = String.fromEnvironment('API_BASE_URL');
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

final Uri _base = validateApiBase(
  _configuredBase.isNotEmpty
      ? _configuredBase
      : (_developmentBuild ? 'https://club-ayuwn.onrender.com' : ''),
  allowLocal: _developmentBuild,
);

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
