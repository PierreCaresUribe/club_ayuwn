import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter/foundation.dart' show kDebugMode, kIsWeb;
import 'package:http/http.dart' as http;

import 'club_shell.dart';
import 'student_portal_page.dart';
import 'appearance.dart';
import 'students_page.dart';
import 'teaching_assignments_page.dart';
import 'accounts_page.dart';
import 'people_page.dart';
import 'finance_page.dart';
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
import 'notice_inbox_controller.dart';
import 'firebase_notice_events.dart';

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
        locale: Locale('es', 'CL'),
        supportedLocales: [Locale('es', 'CL')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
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

class MyApp extends StatefulWidget {
  const MyApp({super.key});

  @override
  State<MyApp> createState() => _MyAppState();
}

class _MyAppState extends State<MyApp> {
  final _appearance = AppearanceController();

  @override
  void initState() {
    super.initState();
    unawaited(_appearance.load());
  }

  @override
  void dispose() {
    _appearance.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AppearanceScope(
      controller: _appearance,
      child: ListenableBuilder(
        listenable: _appearance,
        builder: (context, _) => MaterialApp(
          locale: const Locale('es', 'CL'),
          supportedLocales: const [Locale('es', 'CL')],
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          title: 'Club Ayüwn',
          debugShowCheckedModeBanner: false,
          theme: clubTheme(Brightness.light),
          darkTheme: clubTheme(Brightness.dark),
          themeMode: _appearance.mode,
          builder: localDemoBuild
              ? (context, child) => Column(
                  children: [
                    Material(
                      color: Theme.of(context).colorScheme.secondaryContainer,
                      child: const SafeArea(
                        bottom: false,
                        child: Padding(
                          padding: EdgeInsets.symmetric(
                            horizontal: 16,
                            vertical: 8,
                          ),
                          child: Center(
                            child: Text(
                              'Demostración local · Datos ficticios · Pagos y push externos desactivados',
                            ),
                          ),
                        ),
                      ),
                    ),
                    Expanded(child: child!),
                  ],
                )
              : null,
          home: const LoginPage(),
        ),
      ),
    );
  }
}

class LoginPage extends StatefulWidget {
  const LoginPage({
    super.key,
    this.clientFactory,
    this.notificationController,
    this.inboxController,
    this.noticeEvents,
    this.noticePollInterval = const Duration(minutes: 1),
  });

  final http.Client Function()? clientFactory;
  final NotificationDeviceController? notificationController;
  final NoticeInboxController? inboxController;
  final NoticeEvents? noticeEvents;
  final Duration noticePollInterval;

  @override
  State<LoginPage> createState() => _LoginPageState();
}

class _LoginPageState extends State<LoginPage> with WidgetsBindingObserver {
  final _form = GlobalKey<FormState>();
  final _username = TextEditingController();
  final _password = TextEditingController();

  bool _loading = false;
  bool _closingSession = false;
  String? _error;
  String? _accessToken;
  String _role = '';
  int _sessionGeneration = 0;
  late final NotificationDeviceController _notifications;
  late final NoticeInboxController _inbox;
  StreamSubscription<void>? _foregroundNotices;
  StreamSubscription<NoticeOpening>? _noticeOpenings;
  int _lastOpeningSequence = -1;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _inbox =
        widget.inboxController ??
        NoticeInboxController(
          clientFactory: widget.clientFactory,
          pollInterval: widget.noticePollInterval,
          onExpired: () {
            final token = _accessToken;
            if (token != null) _expireSession(token, _sessionGeneration);
          },
        );
    _inbox.addListener(_inboxChanged);
    final events = widget.noticeEvents ?? FirebaseNoticeEvents();
    _foregroundNotices = events.foreground.listen(
      (_) => unawaited(_inbox.refresh()),
      onError: (_) {},
    );
    _noticeOpenings = events.openings.listen(
      _inbox.requestOpening,
      onError: (_) {},
    );
    unawaited(_initialOpening(events));
    _notifications =
        widget.notificationController ??
        NotificationDeviceController(
          gateway: FirebaseDeviceGateway(),
          clientFactory: widget.clientFactory,
        );
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    unawaited(_foregroundNotices?.cancel());
    unawaited(_noticeOpenings?.cancel());
    _inbox.removeListener(_inboxChanged);
    if (widget.inboxController == null) _inbox.dispose();
    if (widget.notificationController == null) _notifications.dispose();
    _username.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _initialOpening(NoticeEvents events) async {
    final sequence = _inbox.openingSequence;
    try {
      final opening = await events.initialOpening();
      if (mounted && opening != null && sequence == _inbox.openingSequence) {
        _inbox.requestOpening(opening);
      }
    } catch (_) {
      /* Firebase must not block login. */
    }
  }

  void _inboxChanged() {
    if (!mounted) return;
    if (_inbox.opening != null &&
        _lastOpeningSequence != _inbox.openingSequence) {
      _lastOpeningSequence = _inbox.openingSequence;
      Navigator.of(context).popUntil((route) => route.isFirst);
    }
    if (_accessToken == null) setState(() {});
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _inbox.setActive(state == AppLifecycleState.resumed);
  }

  Future<void> _login() async {
    if (_loading || !_form.currentState!.validate()) return;

    setState(() {
      _loading = true;
      _error = null;
    });

    String? token;
    var role = '';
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
          role = body['role'] is String ? body['role'] as String : '';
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
    if (token != null && role != 'student') _notifications.attachSession(token);
    if (token != null && role != 'student') _inbox.attachSession(token);
    setState(() {
      _accessToken = token;
      _role = role;
      if (token != null) _sessionGeneration++;
      _error = error;
      _loading = false;
    });
    if (token != null && role != 'student') {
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

  void _expireSession(String token, int generation) {
    if (!mounted || _accessToken != token || _sessionGeneration != generation) {
      return;
    }
    unawaited(_notifications.endSession(revokeRemoteSession: true));
    _inbox.detach(keepOpening: true);
    _username.clear();
    _password.clear();
    FocusManager.instance.primaryFocus?.unfocus();
    Navigator.of(context).popUntil((route) => route.isFirst);
    setState(() {
      _accessToken = null;
      _role = '';
      _sessionGeneration++;
      _error = 'Tu sesión ya no es válida. Vuelve a iniciar sesión.';
    });
  }

  Widget _buildModule(ClubModule module, String token) => switch (module) {
    ClubModule.finances => FinancePage(
      accessToken: token,
      clientFactory: widget.clientFactory,
    ),
    ClubModule.people => PeoplePage(
      accessToken: token,
      clientFactory: widget.clientFactory,
      assignmentBuilder: (_) => TeachingAssignmentsPage(accessToken: token),
    ),
    ClubModule.students => StudentsPage(
      accessToken: token,
      canManageGuardianships: _role == 'super_admin',
      clientFactory: widget.clientFactory,
    ),
    ClubModule.notices => NoticesPage(
      accessToken: token,
      clientFactory: widget.clientFactory,
      initialDeliveryId: _inbox.opening?.deliveryId,
      openFromNotification: _inbox.opening != null,
      onOpeningHandled: _inbox.consumeOpening,
      inbox: _inbox,
    ),
    ClubModule.training => TrainingSessionsPage(accessToken: token),
    ClubModule.absences => AbsenceNoticesPage(accessToken: token),
    ClubModule.charges => MonthlyChargesPage(
      accessToken: token,
      clientFactory: widget.clientFactory,
    ),
    ClubModule.tariffs => TariffsPage(
      accessToken: token,
      clientFactory: widget.clientFactory,
    ),
    ClubModule.accounts => AccountsPage(accessToken: token),
    ClubModule.assignments => TeachingAssignmentsPage(accessToken: token),
    ClubModule.notifications => NotificationSettingsPage(
      controller: _notifications,
    ),
    ClubModule.notificationProbe => const NotificationProbePage(),
  };

  Future<void> _logout() async {
    final token = _accessToken;
    if (_loading || token == null) return;

    // Local exit also removes root dialogs above the authenticated navigator.
    Navigator.of(context).popUntil((route) => route.isFirst);
    _username.clear();
    _password.clear();
    FocusManager.instance.primaryFocus?.unfocus();
    setState(() {
      _accessToken = null;
      _role = '';
      _sessionGeneration++;
      _loading = true;
      _closingSession = true;
      _error = null;
    });

    unawaited(_notifications.endSession());
    _inbox.detach();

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
    final token = _accessToken;
    final generation = _sessionGeneration;
    if (token != null && _role == 'student') {
      return StudentPortalPage(
        key: ValueKey(generation),
        accessToken: token,
        clientFactory: widget.clientFactory,
        onLogout: _logout,
        onSessionExpired: () => _expireSession(token, generation),
      );
    }
    if (token != null) {
      return ClubShell(
        key: ValueKey(generation),
        role: _role,
        buildModule: (module) => _buildModule(module, token),
        onLogout: _logout,
        onSessionExpired: () => _expireSession(token, generation),
        showNotificationProbe: kDebugMode && !kIsWeb,
        inbox: _inbox,
      );
    }

    return Scaffold(
      backgroundColor: colors.surfaceContainerLow,
      appBar: isDesktopAppearance
          ? AppBar(
              backgroundColor: colors.surfaceContainerLow,
              actions: const [DesktopThemeToggle(), SizedBox(width: 12)],
            )
          : null,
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
                      child: _buildLoginForm(context),
                    ),
                  ),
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
          if (_inbox.opening != null)
            const Padding(
              padding: EdgeInsets.only(bottom: 16),
              child: Text('Inicia sesión para consultar el aviso.'),
            ),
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
