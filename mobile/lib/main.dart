import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

void main() {
  runApp(const MyApp());
}

class MyApp extends StatelessWidget {
  const MyApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Club Ayüwn',
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xFF225A50)),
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
        } else {
          error = 'El servidor no devolvió un token de acceso.';
        }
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
      _error = error;
      _loading = false;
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
      } else {
        _error = 'No se pudo cerrar la sesión. Intenta de nuevo.';
      }
      _loading = false;
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Club Ayüwn')),
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 400),
              child: _accessToken != null
                  ? Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        const Text('Sesión iniciada.'),
                        if (_error != null) ...[
                          const SizedBox(height: 16),
                          Text(
                            _error!,
                            style: TextStyle(
                              color: Theme.of(context).colorScheme.error,
                            ),
                          ),
                        ],
                        const SizedBox(height: 24),
                        FilledButton(
                          onPressed: _loading ? null : _logout,
                          child: Text(_loading ? 'Cerrando…' : 'Cerrar sesión'),
                        ),
                      ],
                    )
                  : Form(
                      key: _form,
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          TextFormField(
                            controller: _username,
                            enabled: !_loading,
                            decoration: const InputDecoration(
                              labelText: 'Usuario',
                            ),
                            textInputAction: TextInputAction.next,
                            validator: (value) =>
                                value == null || value.trim().isEmpty
                                ? 'Escribe tu usuario.'
                                : null,
                          ),
                          const SizedBox(height: 16),
                          TextFormField(
                            controller: _password,
                            enabled: !_loading,
                            decoration: const InputDecoration(
                              labelText: 'Contraseña',
                            ),
                            obscureText: true,
                            autocorrect: false,
                            enableSuggestions: false,
                            onFieldSubmitted: (_) => _login(),
                            validator: (value) => value == null || value.isEmpty
                                ? 'Escribe tu contraseña.'
                                : null,
                          ),
                          if (_error != null) ...[
                            const SizedBox(height: 16),
                            Text(
                              _error!,
                              style: TextStyle(
                                color: Theme.of(context).colorScheme.error,
                              ),
                            ),
                          ],
                          const SizedBox(height: 24),
                          FilledButton(
                            onPressed: _loading ? null : _login,
                            child: Text(
                              _loading ? 'Iniciando…' : 'Iniciar sesión',
                            ),
                          ),
                        ],
                      ),
                    ),
            ),
          ),
        ),
      ),
    );
  }
}
