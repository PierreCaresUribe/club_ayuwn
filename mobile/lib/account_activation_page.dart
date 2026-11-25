import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';

class AccountActivationPage extends StatefulWidget {
  const AccountActivationPage({
    super.key,
    this.recovery = false,
    this.clientFactory,
  });
  final bool recovery;
  final http.Client Function()? clientFactory;

  @override
  State<AccountActivationPage> createState() => _AccountActivationPageState();
}

class _AccountActivationPageState extends State<AccountActivationPage> {
  final _form = GlobalKey<FormState>();
  final _username = TextEditingController();
  final _code = TextEditingController();
  final _password = TextEditingController();
  final _confirmation = TextEditingController();
  bool _busy = false;
  bool _showPassword = false;
  String? _error;

  @override
  void dispose() {
    for (final controller in [_username, _code, _password, _confirmation]) {
      controller.clear();
      controller.dispose();
    }
    super.dispose();
  }

  Future<void> _activate() async {
    if (_busy || !_form.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    final client = widget.clientFactory?.call() ?? http.Client();
    String? error;
    var activated = false;
    try {
      final request =
          http.Request(
              'POST',
              apiUri(
                widget.recovery ? '/api/auth/recover/' : '/api/auth/activate/',
              ),
            )
            ..followRedirects = false
            ..headers['Content-Type'] = 'application/json; charset=UTF-8'
            ..body = jsonEncode({
              'username': _username.text.trim(),
              'code': _code.text,
              'new_password': _password.text,
            });
      final response = await (() async {
        final stream = await client.send(request);
        return http.Response.fromStream(stream);
      })().timeout(const Duration(seconds: 20));
      if (response.statusCode == 200) {
        final data = jsonDecode(utf8.decode(response.bodyBytes));
        activated =
            data is Map &&
            data['detail'] is String &&
            (!widget.recovery || data['status'] == 'completed');
        if (!activated) error = 'La respuesta del servidor no es válida.';
      } else if (response.statusCode == 429) {
        final seconds = int.tryParse(response.headers['retry-after'] ?? '');
        error = seconds == null
            ? 'Demasiadas solicitudes. Espera antes de volver a intentar.'
            : 'Demasiadas solicitudes. Vuelve a intentar en ${((seconds + 59) ~/ 60).clamp(1, 1440)} minutos.';
      } else if (response.statusCode == 400) {
        final data = jsonDecode(utf8.decode(response.bodyBytes));
        final errors = data is Map ? data['new_password'] : null;
        error = errors is List && errors.every((item) => item is String)
            ? errors.join('\n')
            : widget.recovery
            ? 'No se pudo recuperar el acceso. Revisa el usuario y el código o solicita uno nuevo al club.'
            : 'No se pudo activar la cuenta. Revisa el usuario y el código o solicita uno nuevo al club.';
      } else {
        error = widget.recovery
            ? 'No se pudo confirmar el cambio. Intenta iniciar sesión con tu nueva contraseña para comprobarlo.'
            : 'No se pudo confirmar la activación. Intenta iniciar sesión; si no puedes, vuelve a esta pantalla.';
      }
    } on TimeoutException {
      error = widget.recovery
          ? 'El servidor tardó demasiado. Intenta iniciar sesión con tu nueva contraseña para comprobar el cambio.'
          : 'El servidor tardó demasiado. Intenta iniciar sesión para comprobar si se activó la cuenta.';
    } on http.ClientException {
      error = 'No se pudo conectar al servidor. Comprueba la conexión y vuelve a intentar.';
    } on FormatException {
      error = 'La respuesta del servidor no es válida.';
    } finally {
      client.close();
    }
    if (!mounted) return;
    if (activated) {
      final username = _username.text.trim();
      _code.clear();
      _password.clear();
      _confirmation.clear();
      Navigator.of(context).pop(username);
      return;
    }
    setState(() {
      _busy = false;
      _error = error;
    });
  }

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return PopScope(
      canPop: !_busy,
      child: Scaffold(
        appBar: AppBar(
          title: Text(widget.recovery ? 'Recuperar acceso' : 'Activar cuenta'),
        ),
        body: SafeArea(
          child: Center(
            child: SingleChildScrollView(
              padding: const EdgeInsets.all(24),
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 440),
                child: Form(
                  key: _form,
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Icon(Icons.key_outlined, color: colors.primary, size: 40),
                      const SizedBox(height: 16),
                      Text(
                        widget.recovery
                            ? 'Establece una nueva contraseña'
                            : 'Bienvenida a Club Ayüwn',
                        style: Theme.of(context).textTheme.headlineSmall,
                      ),
                      const SizedBox(height: 8),
                      Text(
                        widget.recovery
                            ? 'Solicita al club un código tras verificar tu identidad por un procedimiento autorizado. Caduca en 30 minutos y admite cinco intentos. No basta proporcionar el RUN. Al cambiar tu contraseña se cerrarán las sesiones anteriores.'
                            : 'Usa el usuario y el código que te entregó el club. Aquí eliges tu propia contraseña. El código no sirve para iniciar sesión.',
                      ),
                      const SizedBox(height: 24),
                      TextFormField(
                        controller: _username,
                        enabled: !_busy,
                        maxLength: 150,
                        autocorrect: false,
                        enableSuggestions: false,
                        decoration: const InputDecoration(
                          labelText: 'Usuario entregado por el club',
                          counterText: '',
                        ),
                        textInputAction: TextInputAction.next,
                        validator: (value) =>
                            value == null || value.trim().isEmpty
                            ? 'Escribe tu usuario.'
                            : null,
                      ),
                      const SizedBox(height: 16),
                      TextFormField(
                        controller: _code,
                        enabled: !_busy,
                        maxLength: 64,
                        autocorrect: false,
                        enableSuggestions: false,
                        textCapitalization: TextCapitalization.characters,
                        decoration: InputDecoration(
                          labelText: widget.recovery
                              ? 'Código de recuperación'
                              : 'Código de activación',
                          hintText: 'XXXX-XXXX-XXXX',
                          counterText: '',
                        ),
                        textInputAction: TextInputAction.next,
                        validator: (value) =>
                            value == null || value.trim().isEmpty
                            ? (widget.recovery
                                  ? 'Escribe el código de recuperación.'
                                  : 'Escribe el código de activación.')
                            : null,
                      ),
                      const SizedBox(height: 16),
                      const Text(
                        'Elige una frase larga y difícil de adivinar (15 a 72 caracteres). Evita tu nombre y contraseñas comunes. El servidor comprobará su fortaleza.',
                      ),
                      const SizedBox(height: 12),
                      TextFormField(
                        controller: _password,
                        enabled: !_busy,
                        obscureText: !_showPassword,
                        autocorrect: false,
                        enableSuggestions: false,
                        maxLength: 72,
                        decoration: InputDecoration(
                          labelText: 'Nueva contraseña',
                          suffixIcon: IconButton(
                            tooltip: _showPassword
                                ? 'Ocultar contraseña'
                                : 'Mostrar contraseña',
                            onPressed: _busy
                                ? null
                                : () => setState(
                                    () => _showPassword = !_showPassword,
                                  ),
                            icon: Icon(
                              _showPassword
                                  ? Icons.visibility_off
                                  : Icons.visibility,
                            ),
                          ),
                        ),
                        textInputAction: TextInputAction.next,
                        validator: (value) =>
                            value == null || value.runes.length < 15
                            ? 'Usa al menos 15 caracteres.'
                            : null,
                      ),
                      const SizedBox(height: 12),
                      TextFormField(
                        controller: _confirmation,
                        enabled: !_busy,
                        obscureText: !_showPassword,
                        autocorrect: false,
                        enableSuggestions: false,
                        maxLength: 72,
                        decoration: const InputDecoration(
                          labelText: 'Repetir nueva contraseña',
                          counterText: '',
                        ),
                        textInputAction: TextInputAction.done,
                        onFieldSubmitted: (_) => _activate(),
                        validator: (value) => value != _password.text
                            ? 'Las contraseñas no coinciden.'
                            : null,
                      ),
                      if (_error case final message?) ...[
                        const SizedBox(height: 16),
                        Semantics(
                          liveRegion: true,
                          child: Text(
                            message,
                            style: TextStyle(color: colors.error),
                          ),
                        ),
                      ],
                      const SizedBox(height: 24),
                      FilledButton.icon(
                        onPressed: _busy ? null : _activate,
                        icon: const Icon(Icons.verified_user_outlined),
                        label: Text(
                          _busy
                              ? (widget.recovery
                                    ? 'Actualizando…'
                                    : 'Activando…')
                              : (widget.recovery
                                    ? 'Actualizar contraseña'
                                    : 'Activar mi cuenta'),
                        ),
                      ),
                      TextButton(
                        onPressed: _busy
                            ? null
                            : () => Navigator.of(context).pop(),
                        child: const Text('Volver a iniciar sesión'),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
