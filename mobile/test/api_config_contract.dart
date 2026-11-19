// Standalone Dart test: no Flutter engine, network or user credentials.
import '../lib/api_config.dart';

void require(bool condition) {
  if (!condition) throw StateError('API configuration contract failed');
}

void reject(void Function() action) {
  try {
    action();
  } on FormatException {
    return;
  }
  throw StateError('Unsafe API configuration accepted');
}

void main() {
  if (const bool.fromEnvironment('EXPECT_CONFIGURATION_FAILURE')) {
    reject(() => apiUri('/api/auth/login/'));
    print('Unsafe build configuration rejected');
    return;
  }
  final expected = const String.fromEnvironment(
    'EXPECTED_ORIGIN',
    defaultValue: 'https://club-ayuwn.onrender.com',
  );
  require(apiUri('/api/auth/login/').origin == expected);
  require(
    apiUri('/api/alumnas/?search=Mar%C3%ADa&page=2')
            .queryParameters['search'] ==
        'María',
  );
  for (final url in [
    'http://example.com',
    'https://user:secret@example.com',
    'https://example.com/path',
    'https://example.com?key=secret',
    'https://example.com#secret',
    '',
    'file:///secret',
  ]) {
    reject(() => validateApiBase(url, allowLocal: true));
  }
  for (final host in ['10.0.2.2', '127.0.0.1', 'localhost']) {
    reject(() => validateApiBase('http://$host:8000', allowLocal: false));
    require(
      validateApiBase('http://$host:8000', allowLocal: true).host == host,
    );
  }
  require(
    validateApiBase(
          'https://club-demo.onrender.com',
          allowLocal: false,
        ).scheme ==
        'https',
  );
  for (final path in [
    'https://attacker.example/api/',
    '//attacker.example/api/',
    'api/accounts/',
    '/api/#secret',
  ]) {
    reject(() => apiUri(path));
  }
  print('API contract passed: $expected');
}
