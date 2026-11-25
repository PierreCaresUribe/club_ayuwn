import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart' show kDebugMode;
import 'package:http/http.dart' as http;

import 'students_page.dart';
import 'teaching_assignments_page.dart';
import 'accounts_page.dart';
import 'account_activation_page.dart';
import 'api_config.dart';
import 'notices_page.dart';
import 'training_sessions_page.dart';
import 'absence_notices_page.dart';
import 'tariffs_page.dart';
import 'monthly_charges_page.dart';
import 'firebase_notification_probe.dart';
import 'notification_probe_page.dart';
import 'firebase_device_gateway.dart';
import 'notification_device_controller.dart';
import 'notification_settings_page.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  try {
    apiUri('/healthz/');
    // Notification configuration failure must not prevent API access.
    await prepareFirebaseAndroid();
    runApp(const MyApp());
  } on FormatException {
    runApp(
      const MaterialApp(
        debugShowCheckedModeBanner: false,
        home: Scaffold(
          body: SafeArea(
            child: Center(
              child: Padding(
                padding: EdgeInsets.all(24),
                child: Text(
                  'Esta versión necesita configurar su conexión. Solicita al club una versión actualizada.',
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class MyApp extends StatelessWidget {
  const MyApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Club Ayüwn',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xFF225A50)),
        inputDecorationTheme: InputDecorationTheme(
          border: OutlineInputBorder(borderRadius: BorderRadius.circular(14)),
        ),
        filledButtonTheme: FilledButtonThemeData(
          style: FilledButton.styleFrom(
            minimumSize: const Size(0, 48),
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(14),
            ),
          ),
        ),
      ),
      home: const LoginPage(),
    );
  }
}

class LoginPage extends StatefulWidget {
  const LoginPage({super.key, this.clientFactory, this.notificationController});

  final http.Client Function()? clientFactory;
  final NotificationDeviceController? notificationController;

  @override
  State<LoginPage> createState() => _LoginPageState();
}

class _LoginPageState extends State<LoginPage> {
  final _form = GlobalKey<FormState>();
  final _username = TextEditingController();
  final _password = TextEditingController();

  bool _loading = false;
  bool _closingSession = false;
  String? _error;
  String? _accessToken;
  bool _canManageGuardianships = false;
  bool _canConsultMonthlyCharges = false;
  late final NotificationDeviceController _notifications;

  @override
  void initState() {
    super.initState();
    _notifications =
        widget.notificationController ??
        NotificationDeviceController(
          gateway: FirebaseDeviceGateway(),
          clientFactory: widget.clientFactory,
        );
  }

  @override
  void dispose() {
    if (widget.notificationController == null) _notifications.dispose();
    _username.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _login() async {
    if (_loading || !_form.currentState!.validate()) return;

    setState(() {
      _loading = true;
      _error = null;
    });

    String? token;
    var canManageGuardianships = false;
    var canConsultMonthlyCharges = false;
    String? error;
    final client = widget.clientFactory?.call() ?? http.Client();
    try {
      final request = http.Request('POST', apiUri('/api/auth/login/'))
        ..followRedirects = false
        ..headers['Content-Type'] = 'application/json; charset=UTF-8'
        ..body = jsonEncode({
          'username': _username.text.trim(),
          'password': _password.text,
        });
      final response = await client
          .send(request)
          .then(http.Response.fromStream)
          .timeout(const Duration(seconds: 10));

      if (response.statusCode == 200) {
        final body = jsonDecode(response.body);
        if (body case {'access': final String access} when access.isNotEmpty) {
          token = access;
          canManageGuardianships = body['role'] == 'super_admin';
          canConsultMonthlyCharges = [
            'super_admin',
            'guardian',
          ].contains(body['role']);
        } else {
          error = 'El servidor no devolvió un token de acceso.';
        }
      } else if (response.statusCode == 429) {
        error = 'Demasiados intentos. Espera 15 minutos y vuelve a intentar.';
      } else if (response.statusCode == 401) {
        error = 'Usuario o contraseña incorrectos.';
      } else {
        error = 'No se pudo iniciar sesión. Intenta de nuevo.';
      }
    } on TimeoutException {
      error = 'El servidor tardó demasiado en responder.';
    } on http.ClientException {
      error = 'No se pudo conectar al servidor.';
    } on FormatException {
      error = 'La respuesta del servidor no es válida.';
    } finally {
      client.close();
    }

    if (!mounted) return;
    if (token != null) _password.clear();
    if (token != null) _notifications.attachSession(token);
    setState(() {
      _accessToken = token;
      _canManageGuardianships = canManageGuardianships;
      _canConsultMonthlyCharges = canConsultMonthlyCharges;
      _error = error;
      _loading = false;
    });
    if (token != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && _accessToken == token) {
          unawaited(_notifications.activate(automatic: true));
        }
      });
    }
  }

  Future<void> _openActivation([bool recovery = false]) async {
    final username = await Navigator.of(context).push<String>(
      MaterialPageRoute(
        builder: (_) => AccountActivationPage(
          recovery: recovery,
          clientFactory: widget.clientFactory,
        ),
      ),
    );
    if (!mounted || username == null) return;
    _username.text = username;
    _password.clear();
    setState(() => _error = null);
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          recovery
              ? 'Contraseña actualizada. Inicia sesión con tu nueva contraseña.'
              : 'Cuenta activada. Inicia sesión con tu nueva contraseña.',
        ),
      ),
    );
  }

  Future<void> _openPage(Widget Function(String) buildPage) async {
    final token = _accessToken;
    if (token == null) return;
    final expired = await Navigator.of(context)
        .push<bool>(MaterialPageRoute(builder: (context) => buildPage(token)));
    if (!mounted || expired != true || _accessToken != token) return;
    unawaited(_notifications.endSession(revokeRemoteSession: true));
    setState(() {
      _accessToken = null;
      _canManageGuardianships = false;
      _canConsultMonthlyCharges = false;
      _error = 'Tu sesión ya no es válida. Vuelve a iniciar sesión.';
    });
  }

  Future<void> _logout() async {
    final token = _accessToken;
    if (_loading || token == null) return;

    // Local exit must not depend on connectivity or retain a usable menu.
    _username.clear();
    _password.clear();
    FocusManager.instance.primaryFocus?.unfocus();
    setState(() {
      _accessToken = null;
      _canManageGuardianships = false;
      _canConsultMonthlyCharges = false;
      _loading = true;
      _closingSession = true;
      _error = null;
    });

    unawaited(_notifications.endSession());

    var closed = false;
    final client = widget.clientFactory?.call() ?? http.Client();
    try {
      final request = http.Request('POST', apiUri('/api/auth/logout/'))
        ..followRedirects = false
        ..headers['Authorization'] = 'Bearer $token';
      final response = await client
          .send(request)
          .then(http.Response.fromStream)
          .timeout(const Duration(seconds: 10));
      closed = response.statusCode == 204 || response.statusCode == 401;
    } on TimeoutException {
      closed = false;
    } on http.ClientException {
      closed = false;
    } finally {
      client.close();
    }

    if (!mounted) return;
    setState(() {
      _error = closed ? null : 'Saliste de la app en este dispositivo. No pudimos confirmar el cierre de la sesión en el servidor.';
      _loading = false;
      _closingSession = false;
    });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final signedIn = _accessToken != null;

    return Scaffold(
      backgroundColor: colors.surfaceContainerLow,
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 28),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 440),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  DecoratedBox(
                    decoration: BoxDecoration(
                      color: colors.primary,
                      borderRadius: BorderRadius.circular(24),
                    ),
                    child: Padding(
                      padding: const EdgeInsets.all(24),
                      child: Row(
                        children: [
                          ExcludeSemantics(
                            child: DecoratedBox(
                              decoration: BoxDecoration(
                                color: colors.primaryContainer,
                                borderRadius: BorderRadius.circular(14),
                              ),
                              child: Padding(
                                padding: const EdgeInsets.all(12),
                                child: Icon(
                                  Icons.roller_skating_outlined,
                                  color: colors.onPrimaryContainer,
                                ),
                              ),
                            ),
                          ),
                          const SizedBox(width: 16),
                          Expanded(
                            child: Text(
                              'Club Ayüwn',
                              style: theme.textTheme.headlineSmall?.copyWith(
                                color: colors.onPrimary,
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                  const SizedBox(height: 16),
                  Card.outlined(
                    margin: EdgeInsets.zero,
                    color: colors.surface,
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(24),
                      side: BorderSide(color: colors.outlineVariant),
                    ),
                    child: Padding(
                      padding: const EdgeInsets.all(24),
                      child: signedIn
                          ? _buildHome(context)
                          : _buildLoginForm(context),
                    ),
                  ),
                  if (signedIn) ...[
                    const SizedBox(height: 12),
                    Align(
                      alignment: Alignment.center,
                      child: TextButton.icon(
                        onPressed: _loading ? null : _logout,
                        icon: const Icon(Icons.logout),
                        label: const Text('Cerrar sesión'),
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildLoginForm(BuildContext context) {
    return Form(
      key: _form,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          TextFormField(
            controller: _username,
            enabled: !_loading,
            decoration: const InputDecoration(
              labelText: 'Usuario',
              prefixIcon: Icon(Icons.person_outline),
            ),
            textInputAction: TextInputAction.next,
            validator: (value) => value == null || value.trim().isEmpty
                ? 'Escribe tu usuario.'
                : null,
          ),
          const SizedBox(height: 16),
          TextFormField(
            controller: _password,
            enabled: !_loading,
            decoration: const InputDecoration(
              labelText: 'Contraseña',
              prefixIcon: Icon(Icons.lock_outline),
            ),
            obscureText: true,
            autocorrect: false,
            enableSuggestions: false,
            onFieldSubmitted: (_) => _login(),
            validator: (value) => value == null || value.isEmpty
                ? 'Escribe tu contraseña.'
                : null,
          ),
          if (_error case final message?) ...[
            const SizedBox(height: 16),
            _ErrorNotice(message),
          ],
          const SizedBox(height: 20),
          FilledButton(
            onPressed: _loading ? null : _login,
            child: Text(
              _closingSession
                  ? 'Cerrando sesión…'
                  : (_loading ? 'Iniciando…' : 'Iniciar sesión'),
            ),
          ),
          const SizedBox(height: 8),
          OutlinedButton.icon(
            onPressed: _loading ? null : _openActivation,
            icon: const Icon(Icons.key_outlined),
            label: const Text('Activar cuenta con código'),
          ),
          TextButton(
            onPressed: _loading ? null : () => _openActivation(true),
            child: const Text('Recuperar acceso'),
          ),
        ],
      ),
    );
  }

  Widget _buildHome(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        FilledButton.tonalIcon(
          onPressed: _loading
              ? null
              : () => _openPage(
                  (token) => StudentsPage(
                    accessToken: token,
                    canManageGuardianships: _canManageGuardianships,
                  ),
                ),
          icon: const Icon(Icons.groups_outlined),
          label: const Text('Consultar alumnas'),
        ),
        const SizedBox(height: 12),
        OutlinedButton.icon(
          onPressed: _loading
              ? null
              : () => _openPage((token) => NoticesPage(accessToken: token)),
          icon: const Icon(Icons.campaign_outlined),
          label: const Text('Avisos del club'),
        ),
        const SizedBox(height: 12),
        OutlinedButton.icon(
          onPressed: _loading
              ? null
              : () => _openPage(
                  (_) => NotificationSettingsPage(controller: _notifications),
                ),
          icon: const Icon(Icons.notifications_outlined),
          label: const Text('Notificaciones'),
        ),
        const SizedBox(height: 12),
        OutlinedButton.icon(
          onPressed: _loading
              ? null
              : () => _openPage(
                  (token) => TrainingSessionsPage(accessToken: token),
                ),
          icon: const Icon(Icons.event_outlined),
          label: const Text('Entrenamientos'),
        ),
        const SizedBox(height: 12),
        OutlinedButton.icon(
          onPressed: _loading
              ? null
              : () => _openPage(
                  (token) => AbsenceNoticesPage(accessToken: token),
                ),
          icon: const Icon(Icons.event_note_outlined),
          label: const Text('Avisos de ausencia'),
        ),
        if (_canConsultMonthlyCharges) ...[
          const SizedBox(height: 12),
          OutlinedButton.icon(
            onPressed: _loading
                ? null
                : () => _openPage(
                    (token) => MonthlyChargesPage(accessToken: token),
                  ),
            icon: const Icon(Icons.receipt_long_outlined),
            label: Text(
              _canManageGuardianships ? 'Mensualidades' : 'Mis cobros',
            ),
          ),
        ],
        if (_canManageGuardianships) ...[
          if (kDebugMode) ...[
            const SizedBox(height: 12),
            OutlinedButton.icon(
              onPressed: _loading
                  ? null
                  : () => Navigator.of(context).push(
                      MaterialPageRoute<void>(
                        builder: (_) => const NotificationProbePage(),
                      ),
                    ),
              icon: const Icon(Icons.notifications_outlined),
              label: const Text('Prueba de notificaciones'),
            ),
          ],
          const SizedBox(height: 12),
          OutlinedButton.icon(
            onPressed: _loading
                ? null
                : () => _openPage((token) => TariffsPage(accessToken: token)),
            icon: const Icon(Icons.price_change_outlined),
            label: const Text('Tarifas mensuales'),
          ),
          const SizedBox(height: 12),
          OutlinedButton.icon(
            onPressed: _loading
                ? null
                : () => _openPage(
                    (token) => TeachingAssignmentsPage(accessToken: token),
                  ),
            icon: const Icon(Icons.event_available_outlined),
            label: const Text('Asignaciones docentes'),
          ),
          const SizedBox(height: 12),
          OutlinedButton.icon(
            onPressed: _loading
                ? null
                : () => _openPage((token) => AccountsPage(accessToken: token)),
            icon: const Icon(Icons.admin_panel_settings_outlined),
            label: const Text('Cuentas y acceso'),
          ),
        ],
        if (_error case final message?) ...[
          const SizedBox(height: 16),
          _ErrorNotice(message),
        ],
      ],
    );
  }
}

class _ErrorNotice extends StatelessWidget {
  const _ErrorNotice(this.message);

  final String message;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Semantics(
      liveRegion: true,
      child: DecoratedBox(
        decoration: BoxDecoration(
          color: colors.errorContainer,
          borderRadius: BorderRadius.circular(12),
        ),
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Row(
            children: [
              Icon(Icons.error_outline, color: colors.onErrorContainer),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  message,
                  style: TextStyle(color: colors.onErrorContainer),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
