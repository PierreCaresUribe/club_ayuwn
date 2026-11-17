import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'guardianship_page.dart';
import 'teaching_assignments_page.dart';
import 'accounts_page.dart';

void main() {
  runApp(const MyApp());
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
  const LoginPage({super.key});

  @override
  State<LoginPage> createState() => _LoginPageState();
}

class _LoginPageState extends State<LoginPage> {
  final _form = GlobalKey<FormState>();
  final _username = TextEditingController();
  final _password = TextEditingController();

  bool _loading = false;
  String? _error;
  String? _accessToken;
  List<({int id, String name})>? _students;
  bool _canManageGuardianships = false;

  @override
  void dispose() {
    _username.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _login() async {
    if (_loading || !_form.currentState!.validate()) return;

    if (!kDebugMode) {
      setState(() => _error = 'La API local está disponible en desarrollo.');
      return;
    }

    setState(() {
      _loading = true;
      _error = null;
    });

    String? token;
    var canManageGuardianships = false;
    String? error;
    try {
      final response = await http
          .post(
            Uri.parse('http://10.0.2.2:8000/api/auth/login/'),
            headers: {'Content-Type': 'application/json; charset=UTF-8'},
            body: jsonEncode({
              'username': _username.text.trim(),
              'password': _password.text,
            }),
          )
          .timeout(const Duration(seconds: 10));

      if (response.statusCode == 200) {
        final body = jsonDecode(response.body);
        if (body case {'access': final String access} when access.isNotEmpty) {
          token = access;
          canManageGuardianships = body['role'] == 'super_admin';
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
      error = 'No se pudo conectar a Django.';
    } on FormatException {
      error = 'La respuesta del servidor no es válida.';
    }

    if (!mounted) return;
    if (token != null) _password.clear();
    setState(() {
      _accessToken = token;
      _canManageGuardianships = canManageGuardianships;
      _students = null;
      _error = error;
      _loading = false;
    });
  }

  Future<void> _loadStudents() async {
    final token = _accessToken;
    if (_loading || token == null) return;

    setState(() {
      _loading = true;
      _students = null;
      _error = null;
    });

    List<({int id, String name})>? students;
    String? error;
    var sessionInvalid = false;
    try {
      final response = await http
          .get(
            Uri.parse('http://10.0.2.2:8000/api/alumnas/'),
            headers: {'Authorization': 'Bearer $token'},
          )
          .timeout(const Duration(seconds: 10));

      switch (response.statusCode) {
        case 200:
          final body = jsonDecode(utf8.decode(response.bodyBytes));
          if (body is! List) {
            throw const FormatException('Lista de alumnas inválida.');
          }
          students = [
            for (final entry in body)
              switch (entry) {
                {'id': final int id, 'display_name': final String name} => (
                  id: id,
                  name: name,
                ),
                _ => throw const FormatException('Alumna inválida.'),
              },
          ];
        case 401:
          sessionInvalid = true;
          error = 'Tu sesión ya no es válida. Vuelve a iniciar sesión.';
        case 403:
          error = 'Tu cuenta no tiene permiso para consultar alumnas.';
        default:
          error = 'No se pudo consultar la lista. Intenta de nuevo.';
      }
    } on TimeoutException {
      error = 'El servidor tardó demasiado en responder.';
    } on http.ClientException {
      error = 'No se pudo conectar a Django.';
    } on FormatException {
      error = 'La respuesta del servidor no es válida.';
    }

    if (!mounted) return;
    setState(() {
      if (sessionInvalid) {
        _accessToken = null;
        _canManageGuardianships = false;
      }
      _students = students;
      _error = error;
      _loading = false;
    });
  }

  Future<void> _openAdministration(Widget Function(String) buildPage) async {
    final token = _accessToken;
    if (token == null) return;
    final expired = await Navigator.of(context)
        .push<bool>(MaterialPageRoute(builder: (context) => buildPage(token)));
    if (!mounted || expired != true) return;
    setState(() {
      _accessToken = null;
      _canManageGuardianships = false;
      _students = null;
      _error = 'Tu sesión ya no es válida. Vuelve a iniciar sesión.';
    });
  }

  Future<void> _logout() async {
    final token = _accessToken;
    if (_loading || token == null) return;

    setState(() {
      _loading = true;
      _error = null;
    });

    var closed = false;
    try {
      final response = await http
          .post(
            Uri.parse('http://10.0.2.2:8000/api/auth/logout/'),
            headers: {'Authorization': 'Bearer $token'},
          )
          .timeout(const Duration(seconds: 10));
      closed = response.statusCode == 204 || response.statusCode == 401;
    } on TimeoutException {
      closed = false;
    } on http.ClientException {
      closed = false;
    }

    if (!mounted) return;
    setState(() {
      if (closed) {
        _accessToken = null;
        _canManageGuardianships = false;
        _students = null;
      } else {
        _error = 'No se pudo cerrar la sesión. Intenta de nuevo.';
      }
      _loading = false;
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
                          ? _buildStudentList(context)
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
            child: Text(_loading ? 'Iniciando…' : 'Iniciar sesión'),
          ),
        ],
      ),
    );
  }

  Widget _buildStudentList(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          'Alumnas',
          style: theme.textTheme.titleLarge?.copyWith(
            fontWeight: FontWeight.w700,
          ),
        ),
        const SizedBox(height: 16),
        FilledButton.tonalIcon(
          onPressed: _loading ? null : _loadStudents,
          icon: const Icon(Icons.groups_outlined),
          label: const Text('Consultar alumnas'),
        ),
        if (_canManageGuardianships) ...[
          const SizedBox(height: 12),
          OutlinedButton.icon(
            onPressed: _loading
                ? null
                : () => _openAdministration(
                    (token) => TeachingAssignmentsPage(accessToken: token),
                  ),
            icon: const Icon(Icons.event_available_outlined),
            label: const Text('Asignaciones docentes'),
          ),
          const SizedBox(height: 12),
          OutlinedButton.icon(
            onPressed: _loading
                ? null
                : () => _openAdministration(
                    (token) => AccountsPage(accessToken: token),
                  ),
            icon: const Icon(Icons.admin_panel_settings_outlined),
            label: const Text('Cuentas y acceso'),
          ),
        ],
        if (_loading) ...[
          const SizedBox(height: 16),
          const LinearProgressIndicator(semanticsLabel: 'Procesando solicitud'),
        ],
        if (_students case final students?) ...[
          const SizedBox(height: 16),
          if (students.isEmpty)
            Text(
              'No tienes alumnas autorizadas.',
              style: theme.textTheme.bodyMedium?.copyWith(
                color: colors.onSurfaceVariant,
              ),
            )
          else
            for (final student in students)
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: ListTile(
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(14),
                  ),
                  tileColor: colors.surfaceContainerLow,
                  leading: const Icon(Icons.person_outline),
                  title: Text(student.name),
                  trailing: _canManageGuardianships
                      ? IconButton(
                          tooltip: 'Gestionar tutela',
                          icon: const Icon(Icons.manage_accounts_outlined),
                          onPressed: _loading
                              ? null
                              : () => _openAdministration(
                                  (token) => GuardianshipPage(
                                    studentId: student.id,
                                    studentName: student.name,
                                    accessToken: token,
                                  ),
                                ),
                        )
                      : null,
                ),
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
