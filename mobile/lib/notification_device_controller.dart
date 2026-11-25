import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'request_id.dart';

abstract class NotificationDeviceGateway {
  Stream<Map<String, dynamic>> get challenges;
  Future<String?> register();
  Future<void> unregister();
}

class _DeviceFailure implements Exception {
  const _DeviceFailure(this.status);
  final int status;
}

class NotificationDeviceController {
  NotificationDeviceController({
    required this.gateway,
    http.Client Function()? clientFactory,
    this.operationTimeout = const Duration(seconds: 30),
    this.proofTimeout = const Duration(seconds: 35),
  }) : _factory = clientFactory ?? http.Client.new;

  final NotificationDeviceGateway gateway;
  final http.Client Function() _factory;
  final Duration operationTimeout, proofTimeout;
  final _changes = StreamController<void>.broadcast(sync: true);
  final _clients = <http.Client>{};
  // Shared even if a login screen/controller is replaced in this process.
  static Future<void> _nativeTail = Future<void>.value();
  StreamSubscription<Map<String, dynamic>>? _listener;
  Completer<String?>? _proof;
  String? _token, _fid;
  int _generation = 0;
  bool _disposed = false;
  bool busy = false, enabled = false, denied = false, expired = false;
  String? message;

  Stream<void> get changes => _changes.stream;
  bool get canDisable => _fid != null;

  bool _current(int generation) =>
      !_disposed && generation == _generation && _token != null;
  void _notify() {
    if (!_disposed) _changes.add(null);
  }

  Future<T> _native<T>(Future<T> Function() operation) {
    final result = _nativeTail.then((_) => operation());
    // Retain the actual operation, not its caller's timeout, as the queue tail.
    _nativeTail = result.then<void>(
      (_) {},
      onError: (Object _, StackTrace __) {},
    );
    return result;
  }

  void _invalidate() {
    _generation++;
    final listener = _listener;
    _listener = null;
    if (listener != null)
      unawaited(listener.cancel().catchError((Object _) {}));
    final proof = _proof;
    _proof = null;
    if (proof != null && !proof.isCompleted) proof.complete(null);
    for (final client in _clients.toList()) {
      client.close();
    }
    _clients.clear();
    _fid = null;
    busy = enabled = denied = expired = false;
    message = null;
  }

  Future<void> _cleanNative() async {
    try {
      await _native(gateway.unregister).timeout(operationTimeout);
    } catch (_) {
      /* Remote revocation and generic payloads remain the boundary. */
    }
  }

  void attachSession(String token) {
    if (_disposed) return;
    final previous = _token;
    _invalidate();
    _token = token;
    if (previous != null && previous != token)
      unawaited(_logoutRemote(previous));
    // Also remove an SDK registration left by an earlier app process/account.
    unawaited(_cleanNative());
    _notify();
  }

  Future<void> endSession({bool revokeRemoteSession = false}) async {
    if (_disposed) return;
    final token = _token;
    _invalidate();
    _token = null;
    _notify();
    final cleanup = _cleanNative();
    if (revokeRemoteSession && token != null) await _logoutRemote(token);
    await cleanup;
  }

  Future<void> _logoutRemote(String token) async {
    final client = _factory();
    try {
      final request = http.Request('POST', apiUri('/api/auth/logout/'))
        ..followRedirects = false
        ..headers['Authorization'] = 'Bearer $token';
      await client.send(request).timeout(operationTimeout);
    } catch (_) {
      /* Best effort only; this can never restore access. */
    } finally {
      client.close();
    }
  }

  Future<dynamic> _post(
    String token,
    String path,
    Map<String, String> data,
    int expected,
  ) async {
    final client = _factory();
    _clients.add(client);
    try {
      final request = http.Request('POST', apiUri(path))
        ..followRedirects = false
        ..headers['Authorization'] = 'Bearer $token'
        ..headers['Content-Type'] = 'application/json; charset=UTF-8'
        ..body = jsonEncode(data);
      final response = await client
          .send(request)
          .then(http.Response.fromStream)
          .timeout(operationTimeout);
      if (response.statusCode != expected)
        throw _DeviceFailure(response.statusCode);
      if (expected == 204) return null;
      return jsonDecode(utf8.decode(response.bodyBytes));
    } finally {
      _clients.remove(client);
      client.close();
    }
  }

  Future<void> activate() async {
    if (_disposed || busy || _token == null || canDisable) return;
    final generation = _generation, token = _token!;
    busy = true;
    denied = expired = false;
    message = null;
    _notify();
    StreamSubscription<Map<String, dynamic>>? subscription;
    try {
      final fid = await _native<String?>(() async {
        if (!_current(generation)) return null;
        return gateway.register();
      }).timeout(operationTimeout);
      if (!_current(generation)) return;
      if (fid == null) {
        denied = true;
        message = 'Las notificaciones están desactivadas en Android. Puedes habilitarlas en sus ajustes.';
        return;
      }
      if (fid.length != 22 || !RegExp(r'^[A-Za-z0-9_-]{22}$').hasMatch(fid))
        throw const FormatException();
      final requestId = newRequestId();
      final proof = Completer<String?>();
      _proof = proof;
      // A valid proof can arrive before the HTTP acknowledgement.
      subscription = gateway.challenges.listen(
        (data) {
          if (!_current(generation) ||
              proof.isCompleted ||
              data['type'] != 'device_binding' ||
              data['request_id'] != requestId)
            return;
          final nonce = data['nonce'];
          if (nonce is String &&
              nonce.length == 43 &&
              RegExp(r'^[A-Za-z0-9_-]{43}$').hasMatch(nonce))
            proof.complete(nonce);
        },
        onError: (Object _) {
          if (!proof.isCompleted) proof.complete(null);
        },
      );
      _listener = subscription;
      final ack = await _post(token, '/api/notifications/device/challenge/', {
        'request_id': requestId,
        'fid': fid,
      }, 202);
      if (!_current(generation)) return;
      if (ack is! Map ||
          ack['request_id'] != requestId ||
          ack['status'] != 'pending') {
        throw const FormatException();
      }
      final nonce = await proof.future.timeout(proofTimeout);
      if (!_current(generation)) return;
      if (nonce == null) throw const FormatException();
      final result = await _post(token, '/api/notifications/device/confirm/', {
        'request_id': requestId,
        'nonce': nonce,
      }, 200);
      if (!_current(generation)) return;
      if (result is! Map || result['registered'] != true)
        throw const FormatException();
      _fid = fid;
      enabled = true;
      message = 'Este dispositivo quedó vinculado a tu cuenta.';
    } on _DeviceFailure catch (error) {
      if (_current(generation)) _failure(error.status);
    } catch (_) {
      if (_current(generation)) message = 'No pudimos confirmar este dispositivo. Comprueba la conexión y vuelve a intentar.';
    } finally {
      try {
        await subscription?.cancel();
      } catch (_) {
        /* Never retain a busy screen after cancellation. */
      }
      if (_current(generation)) {
        _listener = null;
        _proof = null;
        busy = false;
        _notify();
      }
    }
  }

  void _failure(int status) {
    expired = status == 401;
    message = expired
        ? 'Tu sesión venció. Vuelve a iniciar sesión.'
        : status == 429
        ? 'Espera 15 minutos antes de volver a preparar este dispositivo.'
        : status == 409
        ? 'La preparación cambió. Vuelve a intentar.'
        : 'No pudimos confirmar el cambio. Comprueba la conexión y vuelve a intentar.';
  }

  Future<void> deactivate() async {
    if (_disposed || busy || _token == null || _fid == null) return;
    final generation = _generation, token = _token!, fid = _fid!;
    busy = true;
    enabled = false;
    message = null;
    expired = false;
    _notify();
    final cleanup = _cleanNative();
    try {
      await _post(token, '/api/notifications/device/disable/', {
        'fid': fid,
      }, 204);
      if (!_current(generation)) return;
      _fid = null;
      message =
          'Notificaciones desactivadas para esta cuenta en este dispositivo.';
    } on _DeviceFailure catch (error) {
      if (_current(generation)) _failure(error.status);
    } catch (_) {
      if (_current(generation))
        message = 'No pudimos confirmar la desactivación. Vuelve a intentar.';
    } finally {
      await cleanup;
      if (_current(generation)) {
        busy = false;
        _notify();
      }
    }
  }

  void dispose() {
    if (_disposed) return;
    _invalidate();
    _token = null;
    _disposed = true;
    unawaited(_changes.close());
  }
}
