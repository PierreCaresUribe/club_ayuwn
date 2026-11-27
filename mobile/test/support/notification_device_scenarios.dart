// Shared protocol scenarios: Flutter tests and a plain Dart execution use the
// same assertions, without Firebase, an emulator or a real API connection.
import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'package:club_ayuwn/notification_device_controller.dart';

const testFid = 'caaaaaaaaaaaaaaaaaaaaa';
final testNonce = List.filled(43, 'n').join();
const testToken = 'synthetic-session-A';

void verify(bool condition, String message) {
  if (!condition) throw StateError(message);
}

Future<void> until(bool Function() condition) async {
  for (var index = 0; index < 100 && !condition(); index++) {
    await Future<void>.delayed(const Duration(milliseconds: 1));
  }
  verify(condition(), 'Expected asynchronous operation did not start');
}

class FakeDeviceGateway implements NotificationDeviceGateway {
  final events = StreamController<Map<String, dynamic>>.broadcast(sync: true);
  Future<String?> Function()? registerAction;
  Future<void> Function()? unregisterAction;
  final order = <String>[];
  int registrations = 0, unregistrations = 0;
  bool permission = true;
  NotificationPermission automaticState = NotificationPermission.unavailable;
  bool automaticSuppressed = false;
  int automaticChecks = 0;
  Future<NotificationPermission> Function()? automaticAction;
  Future<void> Function(bool enabled)? preferenceAction;
  @override
  Future<NotificationPermission> automaticPermission() async {
    automaticChecks++;
    if (automaticAction != null) return automaticAction!();
    return automaticSuppressed
        ? NotificationPermission.disabledInApp
        : automaticState;
  }

  @override
  Future<void> setAutomaticEnabled(bool enabled) async {
    if (preferenceAction != null) return preferenceAction!(enabled);
    automaticSuppressed = !enabled;
  }

  @override
  Stream<Map<String, dynamic>> get challenges => events.stream;
  @override
  Future<String?> register() async {
    registrations++;
    order.add('register');
    if (automaticState == NotificationPermission.notAsked) {
      automaticState = permission
          ? NotificationPermission.granted
          : NotificationPermission.denied;
    }
    return registerAction != null
        ? registerAction!()
        : (permission ? testFid : null);
  }

  @override
  Future<void> unregister() async {
    unregistrations++;
    order.add('unregister');
    await unregisterAction?.call();
  }
}

typedef DeviceHandler = Future<http.Response> Function(
  http.Request request,
  Map<String, dynamic> data,
);

class DeviceHarness {
  DeviceHarness() {
    controller = NotificationDeviceController(
      gateway: gateway,
      clientFactory: clientFactory,
      operationTimeout: const Duration(milliseconds: 250),
      proofTimeout: const Duration(milliseconds: 250),
    );
    controller.attachSession(testToken);
  }
  final gateway = FakeDeviceGateway();
  final calls = <http.Request>[];
  late final NotificationDeviceController controller;
  DeviceHandler? challenge, confirm, disable;

  http.Client clientFactory() => MockClient((request) async {
    if (request.url.path == '/api/avisos/no-leidos/')
      return json({'unread_count': 0}, 200);
    calls.add(request);
    verify(
      !request.followRedirects,
      'A notification request followed a redirect',
    );
    verify(
      request.method == 'POST',
      'A notification request used an unexpected verb',
    );
    final data = request.body.isEmpty
        ? <String, dynamic>{}
        : jsonDecode(request.body) as Map<String, dynamic>;
    if (request.url.path == '/api/auth/logout/') return http.Response('', 204);
    if (request.url.path == '/api/auth/login/') {
      return json({'access': testToken, 'role': 'guardian'}, 200);
    }
    if (request.url.path.endsWith('/challenge/')) {
      if (challenge != null) return challenge!(request, data);
      proof(data['request_id'] as String);
      return acknowledgement(data);
    }
    if (request.url.path.endsWith('/confirm/')) {
      if (confirm != null) return confirm!(request, data);
      verify(
        data['nonce'] == testNonce,
        'An unrelated challenge was confirmed',
      );
      return json({'registered': true}, 200);
    }
    if (request.url.path.endsWith('/disable/')) {
      if (disable != null) return disable!(request, data);
      return http.Response('', 204);
    }
    throw StateError('Unexpected local test route');
  });

  static http.Response json(Object body, int status) => http.Response(
    jsonEncode(body),
    status,
    headers: {'content-type': 'application/json; charset=utf-8'},
  );
  http.Response acknowledgement(Map<String, dynamic> data) =>
      json({'request_id': data['request_id'], 'status': 'pending'}, 202);
  void proof(String requestId, {String? nonce}) => gateway.events.add({
    'type': 'device_binding',
    'request_id': requestId,
    'nonce': nonce ?? testNonce,
  });
  List<http.Request> path(String suffix) =>
      calls.where((request) => request.url.path.endsWith(suffix)).toList();
  Future<void> ready() => Future<void>.delayed(Duration.zero);
  Future<void> close() async {
    controller.dispose();
    await gateway.events.close();
  }
}

typedef DeviceScenario = ({
  String name,
  Future<void> Function(DeviceHarness fixture) run,
});

List<DeviceScenario> deviceScenarios() => [
  (
    name: 'El primer acceso prepara el permiso y vincula automáticamente',
    run: (h) async {
      h.gateway.automaticState = NotificationPermission.notAsked;
      await h.controller.activate(automatic: true);
      verify(
        h.controller.enabled && h.gateway.registrations == 1,
        'First-login preparation did not complete',
      );
      verify(
        h.gateway.automaticState == NotificationPermission.granted,
        'Permission decision was not retained',
      );
    },
  ),
  (
    name:
        'Con permiso concedido vincula al nuevo acceso sin un botón adicional',
    run: (h) async {
      h.gateway.automaticState = NotificationPermission.granted;
      await h.controller.activate(automatic: true);
      verify(
        h.controller.enabled,
        'Existing permission did not allow preparation',
      );
      await h.controller.endSession();
      h.controller.attachSession('synthetic-session-B');
      await h.controller.activate(automatic: true);
      verify(
        h.controller.enabled && h.path('/confirm/').length == 2,
        'New account did not get its own proof',
      );
      verify(
        h.path('/confirm/').last.headers['Authorization'] ==
            'Bearer synthetic-session-B',
        'Wrong account automatically registered',
      );
    },
  ),
  (
    name: 'Un rechazo previo de Android no vuelve a solicitar permiso',
    run: (h) async {
      h.gateway.automaticState = NotificationPermission.denied;
      await h.controller.activate(automatic: true);
      verify(
        h.controller.denied && h.gateway.registrations == 0 && h.calls.isEmpty,
        'Denial triggered a new prompt',
      );
    },
  ),
  (
    name: 'Rechazar el primer permiso se respeta al volver a iniciar sesión',
    run: (h) async {
      h.gateway.automaticState = NotificationPermission.notAsked;
      h.gateway.permission = false;
      await h.controller.activate(automatic: true);
      await h.controller.endSession();
      h.controller.attachSession('synthetic-session-B');
      await h.controller.activate(automatic: true);
      verify(
        h.gateway.registrations == 1 && h.calls.isEmpty,
        'A rejected prompt was repeated',
      );
    },
  ),
  (
    name: 'La preparación automática no se repite dentro de la misma sesión',
    run: (h) async {
      h.gateway.automaticState = NotificationPermission.denied;
      await h.controller.activate(automatic: true);
      await h.controller.activate(automatic: true);
      verify(h.gateway.automaticChecks == 1, 'Repeated automatic preparation');
    },
  ),
  (
    name: 'Desactivar en la app se conserva y solo una activación expresa lo revierte',
    run: (h) async {
      h.gateway.automaticState = NotificationPermission.granted;
      await h.controller.activate(automatic: true);
      await h.controller.deactivate();
      await h.controller.endSession();
      h.controller.attachSession('synthetic-session-B');
      await h.controller.activate(automatic: true);
      verify(
        !h.controller.enabled && h.gateway.registrations == 1,
        'App opt-out was overridden',
      );
      await h.controller.activate();
      verify(
        h.controller.enabled && !h.gateway.automaticSuppressed,
        'Explicit opt-in could not restore preparation',
      );
    },
  ),
  (
    name: 'Una consulta de permiso tardía no activa una cuenta que ya salió',
    run: (h) async {
      final pending = Completer<NotificationPermission>();
      h.gateway.automaticAction = () => pending.future;
      final activation = h.controller.activate(automatic: true);
      await until(() => h.gateway.automaticChecks == 1);
      final exit = h.controller.endSession();
      pending.complete(NotificationPermission.granted);
      await Future.wait([activation, exit]);
      verify(
        h.gateway.registrations == 0 &&
            h.calls.isEmpty &&
            !h.controller.enabled,
        'Late permission restored old consent',
      );
    },
  ),
  (
    name: 'Un error al guardar la elección no impide la desactivación remota ni promete persistencia',
    run: (h) async {
      await h.controller.activate();
      h.gateway.preferenceAction = (_) async =>
          throw StateError('private-storage-detail');
      await h.controller.deactivate();
      verify(
        h.path('/disable/').length == 1 && !h.controller.canDisable,
        'Preference failure prevented remote disable',
      );
      verify(
        (h.controller.message ?? '').contains('No pudimos guardar'),
        'Failed persistence was promised',
      );
      verify(
        !(h.controller.message ?? '').contains('private-storage-detail'),
        'Storage detail leaked',
      );
    },
  ),
  (
    name: 'Requiere una acción expresa para registrar el dispositivo',
    run: (h) async {
      verify(
        h.gateway.registrations == 0 && h.calls.isEmpty,
        'Registration was automatic',
      );
      verify(
        !h.controller.enabled && !h.controller.canDisable,
        'Consent appeared without a proof',
      );
    },
  ),
  (
    name: 'Recibe la prueba antes de la respuesta HTTP y confirma sin mostrar secretos',
    run: (h) async {
      await h.controller.activate();
      verify(
        h.controller.enabled && h.controller.canDisable,
        'A valid early proof did not complete',
      );
      verify(h.path('/confirm/').length == 1, 'Confirmation was not unique');
      verify(
        !(h.controller.message ?? '').contains(testFid) &&
            !(h.controller.message ?? '').contains(testNonce),
        'Secret shown',
      );
    },
  ),
  (
    name: 'Ignora mensajes ajenos y códigos malformados',
    run: (h) async {
      h.challenge = (_, data) async {
        h.proof('unrelated-request', nonce: 'o' * 43);
        h.proof(data['request_id'] as String, nonce: 'short');
        h.gateway.events.add({
          'type': 'other',
          'request_id': data['request_id'],
          'nonce': 'o' * 43,
        });
        h.proof(data['request_id'] as String);
        return h.acknowledgement(data);
      };
      await h.controller.activate();
      verify(
        h.controller.enabled,
        'A foreign message replaced the local proof',
      );
    },
  ),
  (
    name: 'Un acuse sin prueba vence y no registra',
    run: (h) async {
      h.challenge = (_, data) async => h.acknowledgement(data);
      await h.controller.activate();
      verify(
        !h.controller.enabled && h.path('/confirm/').isEmpty,
        'Acknowledgement alone registered',
      );
    },
  ),
  (
    name: 'Denegar el permiso no envía solicitudes al backend',
    run: (h) async {
      h.gateway.permission = false;
      await h.controller.activate();
      verify(
        h.controller.denied && h.calls.isEmpty && !h.controller.enabled,
        'Permission denial was ignored',
      );
    },
  ),
  (
    name: 'La denegación o respuesta inválida no se muestra como éxito',
    run: (h) async {
      for (final status in [403, 503, 302, 200]) {
        h.confirm = (_, __) async => DeviceHarness.json({
          'detail': 'private-provider-detail',
          'registered': false,
        }, status);
        await h.controller.activate();
        verify(
          !h.controller.enabled && !h.controller.canDisable,
          'A rejection registered the device',
        );
        verify(
          !(h.controller.message ?? '').contains('private-provider-detail'),
          'Provider detail shown',
        );
      }
    },
  ),
  (
    name: 'Una sesión vencida exige volver a iniciar sesión',
    run: (h) async {
      h.confirm = (_, __) async => http.Response('', 401);
      await h.controller.activate();
      verify(
        h.controller.expired && !h.controller.enabled,
        'Expired credentials were accepted',
      );
    },
  ),
  (
    name: 'Cambiar de cuenta invalida una preparación anterior pendiente',
    run: (h) async {
      final ack = Completer<http.Response>();
      Map<String, dynamic>? oldData;
      h.challenge = (_, data) async {
        oldData = data;
        h.proof(data['request_id'] as String);
        return ack.future;
      };
      final activation = h.controller.activate();
      await until(() => oldData != null);
      h.controller.attachSession('synthetic-session-B');
      ack.complete(h.acknowledgement(oldData!));
      await activation;
      verify(
        h.path('/confirm/').isEmpty && !h.controller.enabled,
        'Old account proof survived',
      );
      h.challenge = null;
      await h.controller.activate();
      verify(h.controller.enabled, 'The new account could not register');
      verify(
        h.path('/confirm/').single.headers['Authorization'] ==
            'Bearer synthetic-session-B',
        'Wrong account confirmed',
      );
      verify(
        h
            .path('/logout/')
            .any((r) => r.headers['Authorization'] == 'Bearer $testToken'),
        'Old session not revoked',
      );
    },
  ),
  (
    name:
        'Cerrar sesión impide que una confirmación tardía restaure el registro',
    run: (h) async {
      final response = Completer<http.Response>();
      h.confirm = (_, __) => response.future;
      final activation = h.controller.activate();
      await until(() => h.path('/confirm/').isNotEmpty);
      await h.controller.endSession(revokeRemoteSession: true);
      response.complete(DeviceHarness.json({'registered': true}, 200));
      await activation;
      verify(
        !h.controller.enabled && !h.controller.canDisable && !h.controller.busy,
        'Late reply restored consent',
      );
      final requests = h.calls.length;
      await h.controller.activate();
      verify(h.calls.length == requests, 'Registration survived local logout');
    },
  ),
  (
    name: 'La limpieza nativa anterior termina antes del registro de la nueva cuenta',
    run: (h) async {
      final registration = Completer<String?>();
      h.gateway.registerAction = () async =>
          h.gateway.registrations == 1 ? registration.future : testFid;
      final old = h.controller.activate();
      await until(() => h.gateway.registrations == 1);
      final clearing = h.controller.endSession();
      h.controller.attachSession('synthetic-session-B');
      final next = h.controller.activate();
      try {
        await h.ready();
        verify(
          h.gateway.registrations == 1 && !h.controller.enabled,
          'New registration raced cleanup',
        );
      } finally {
        registration.complete(testFid);
      }
      await Future.wait([old, clearing, next]);
      verify(
        h.controller.enabled && h.gateway.order.last == 'register',
        'Late unregistration disabled the new account',
      );
    },
  ),
  (
    name: 'Una desactivación fallida permite reintentar y no anuncia éxito',
    run: (h) async {
      await h.controller.activate();
      h.disable = (_, __) async => http.Response('', 503);
      await h.controller.deactivate();
      verify(
        h.controller.canDisable && !h.controller.enabled,
        'Unconfirmed disable was lost',
      );
      verify(
        !(h.controller.message ?? '').startsWith('Notificaciones desactivadas'),
        'False disable success',
      );
      h.disable = null;
      await h.controller.deactivate();
      verify(
        !h.controller.canDisable && !h.controller.enabled,
        'Retry failed to clear consent',
      );
    },
  ),
  (
    name: 'Un controlador anterior no desregistra el dispositivo de una nueva pantalla de acceso',
    run: (h) async {
      await h.controller.activate();
      final pendingCleanup = Completer<void>();
      h.gateway.unregisterAction = () => pendingCleanup.future;
      final previousExit = h.controller.endSession();
      await until(() => h.gateway.unregistrations == 2);
      h.controller.dispose();
      final next = DeviceHarness();
      final activation = next.controller.activate();
      try {
        await next.ready();
        verify(
          next.gateway.registrations == 0,
          'Cleanup from a previous controller was bypassed',
        );
      } finally {
        pendingCleanup.complete();
      }
      try {
        await Future.wait([previousExit, activation]);
        verify(
          next.controller.enabled,
          'The replacement controller did not register',
        );
        await h.controller.endSession();
        verify(
          h.gateway.unregistrations == 2,
          'Disposed controller unregistered another account',
        );
        verify(
          next.gateway.order.last == 'register',
          'A late cleanup followed the new registration',
        );
      } finally {
        await next.close();
      }
    },
  ),
  (
    name: 'Un acuse con otro identificador no permite confirmar',
    run: (h) async {
      String? oldId;
      h.challenge = (_, data) async {
        oldId = data['request_id'] as String;
        h.proof(oldId!);
        return DeviceHarness.json({
          'request_id': 'wrong-id',
          'status': 'pending',
        }, 202);
      };
      await h.controller.activate();
      verify(h.path('/confirm/').isEmpty, 'Wrong acknowledgement was accepted');
      h.challenge = (_, data) async {
        verify(
          data['request_id'] != oldId,
          'The retry reused an expired logical operation',
        );
        h.proof(oldId!, nonce: 'o' * 43);
        h.proof(data['request_id'] as String);
        return h.acknowledgement(data);
      };
      await h.controller.activate();
      verify(
        h.controller.enabled && h.path('/confirm/').length == 1,
        'The fresh proof did not complete',
      );
    },
  ),
  (
    name: 'Eliminar el controlador descarta resultados y mensajes pendientes',
    run: (h) async {
      final ack = Completer<http.Response>();
      Map<String, dynamic>? pending;
      h.challenge = (_, data) async {
        pending = data;
        return ack.future;
      };
      final activation = h.controller.activate();
      await until(() => pending != null);
      h.controller.dispose();
      h.proof(pending!['request_id'] as String);
      ack.complete(h.acknowledgement(pending!));
      await activation;
      verify(
        h.path('/confirm/').isEmpty && !h.controller.enabled,
        'Disposed controller completed a proof',
      );
    },
  ),
  (
    name: 'Errores nativos o de red no muestran identificadores ni secretos',
    run: (h) async {
      h.gateway.registerAction = () async =>
          throw StateError(testFid + testNonce);
      await h.controller.activate();
      verify(
        !h.controller.enabled &&
            !(h.controller.message ?? '').contains(testFid),
        'Native detail leaked',
      );
      h.gateway.registerAction = null;
      h.challenge = (_, __) async => throw http.ClientException(testNonce);
      await h.controller.activate();
      verify(
        !h.controller.enabled && h.path('/confirm/').isEmpty,
        'A network failure confirmed',
      );
      verify(
        !(h.controller.message ?? '').contains(testNonce),
        'Network detail leaked',
      );
    },
  ),
];

Future<void> runDeviceScenario(DeviceScenario scenario) async {
  final fixture = DeviceHarness();
  try {
    await fixture.ready();
    await scenario.run(fixture);
  } finally {
    await fixture.close();
  }
}

Future<void> main() async {
  for (final scenario in deviceScenarios()) {
    await runDeviceScenario(scenario);
  }
  // ignore: avoid_print -- standalone protocol verification, never application data.
  print('${deviceScenarios().length} notification protocol checks passed');
}
