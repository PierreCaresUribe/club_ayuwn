import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;

class _RequestFailed implements Exception {
  const _RequestFailed(this.status, this.errors);
  final int status;
  final Map<String, String> errors;
}

class AccountRegistrationPage extends StatefulWidget {
  const AccountRegistrationPage({
    super.key,
    required this.accessToken,
    required this.role,
  }) : assert(role == 'guardian' || role == 'teacher');

  final String accessToken;
  final String role;

  @override
  State<AccountRegistrationPage> createState() =>
      _AccountRegistrationPageState();
}

class _AccountRegistrationPageState extends State<AccountRegistrationPage> {
  final _form = GlobalKey<FormState>();
  final _firstName = TextEditingController();
  final _lastName = TextEditingController();
  final _password = TextEditingController();
  final _confirmation = TextEditingController();
  final _client = http.Client();
  late final String _requestId;
  bool _busy = false;
  bool _forbidden = false;
  bool _needsReview = false;
  bool _showPassword = false;
  bool _showConfirmation = false;
  String? _error;
  Map<String, String> _fieldErrors = {};

  bool get _isGuardian => widget.role == 'guardian';

  @override
  void initState() {
    super.initState();
    final random = Random.secure();
    final bytes = List.generate(16, (_) => random.nextInt(256));
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    _requestId = bytes
        .map((byte) => byte.toRadixString(16).padLeft(2, '0'))
        .join();
  }

  @override
  void dispose() {
    _firstName.dispose();
    _lastName.dispose();
    _password.dispose();
    _confirmation.dispose();
    _client.close();
    super.dispose();
  }

  Future<http.Response> _request() async {
    final request =
        http.Request(
            'POST',
            Uri.parse('http://10.0.2.2:8000/api/accounts/registro/'),
          )
          ..followRedirects = false
          ..headers['Authorization'] = 'Bearer ${widget.accessToken}'
          ..headers['Content-Type'] = 'application/json; charset=UTF-8'
          ..body = jsonEncode({
            'request_id': _requestId,
            'role': widget.role,
            'first_name': _firstName.text.trim(),
            'last_name': _lastName.text.trim(),
            'password': _password.text,
            'password_confirm': _confirmation.text,
          });
    final response = await _client
        .send(request)
        .then(http.Response.fromStream)
        .timeout(const Duration(seconds: 10));
    if (response.statusCode != 200 && response.statusCode != 201) {
      final errors = <String, String>{};
      if (response.statusCode == 400 || response.statusCode == 409) {
        final data = jsonDecode(utf8.decode(response.bodyBytes));
        if (data is Map<String, dynamic>) {
          for (final entry in data.entries) {
            if (entry.value is String) {
              errors[entry.key] = entry.value as String;
            } else if (entry.value is List) {
              final messages = (entry.value as List)
                  .whereType<String>()
                  .toList();
              if (messages.isNotEmpty) errors[entry.key] = messages.join('\n');
            }
          }
        }
      }
      throw _RequestFailed(response.statusCode, errors);
    }
    return response;
  }

  Future<void> _save() async {
    if (_busy || _forbidden || _needsReview || !_form.currentState!.validate())
      return;
    FocusScope.of(context).unfocus();
    setState(() {
      _busy = true;
      _error = null;
      _fieldErrors = {};
    });
    try {
      final response = await _request();
      final body = jsonDecode(utf8.decode(response.bodyBytes));
      if (body
          case {
            'id': final int id,
            'username': final String username,
            'role': final String role,
          }
          when id > 0 && username.isNotEmpty && role == widget.role) {
        _password.clear();
        _confirmation.clear();
        if (!mounted) return;
        await showDialog<void>(
          context: context,
          barrierDismissible: false,
          builder: (dialogContext) => AlertDialog(
            title: const Text('Cuenta creada'),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('${_firstName.text.trim()} ${_lastName.text.trim()}'),
                const SizedBox(height: 16),
                const Text('Usuario de acceso asignado'),
                const SizedBox(height: 6),
                SelectableText(
                  username,
                  style: Theme.of(dialogContext).textTheme.titleMedium,
                ),
              ],
            ),
            actions: [
              TextButton.icon(
                onPressed: () async {
                  await Clipboard.setData(ClipboardData(text: username));
                  if (mounted) {
                    ScaffoldMessenger.of(context).showSnackBar(
                      const SnackBar(content: Text('Usuario copiado.')),
                    );
                  }
                },
                icon: const Icon(Icons.copy_outlined),
                label: const Text('Copiar usuario'),
              ),
              FilledButton(
                onPressed: () => Navigator.of(dialogContext).pop(),
                child: const Text('Continuar'),
              ),
            ],
          ),
        );
        if (mounted) Navigator.of(context).pop('created');
      } else {
        throw const FormatException();
      }
    } on _RequestFailed catch (failure) {
      if (!mounted) return;
      if (failure.status == 401) {
        Navigator.of(context).pop('expired');
        return;
      }
      setState(() {
        _fieldErrors = failure.errors;
        _error = switch (failure.status) {
          403 => 'Tu cuenta no tiene permiso para crear cuentas.',
          400 => 'Revisa los campos indicados.',
          409 =>
            failure.errors['detail'] ??
                'Revisa la lista antes de repetir el registro.',
          _ => 'No se pudo crear la cuenta.',
        };
        if (failure.status == 403) _forbidden = true;
        if (failure.status == 409) _needsReview = true;
      });
    } on TimeoutException {
      if (mounted) {
        setState(
          () => _error =
              'El servidor tardó demasiado. Puedes reintentar este envío.',
        );
      }
    } on http.ClientException {
      if (mounted) {
        setState(
          () => _error =
              'No se pudo conectar al servidor. Puedes reintentar este envío.',
        );
      }
    } on FormatException {
      if (mounted) {
        setState(
          () => _error = 'La respuesta del servidor es inválida. Revisa la lista antes de repetir el registro.',
        );
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  InputDecoration _decoration(String label, String field) => InputDecoration(
    labelText: label,
    errorText: _fieldErrors[field],
    counterText: '',
  );

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final enabled = !_busy && !_forbidden && !_needsReview;
    return Scaffold(
      backgroundColor: theme.colorScheme.surfaceContainerLow,
      appBar: AppBar(
        title: Text(_isGuardian ? 'Crear apoderado' : 'Crear docente'),
      ),
      body: SafeArea(
        child: Align(
          alignment: Alignment.topCenter,
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(20),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 440),
              child: Card.outlined(
                margin: EdgeInsets.zero,
                child: Padding(
                  padding: const EdgeInsets.all(24),
                  child: Form(
                    key: _form,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        if (_busy)
                          const LinearProgressIndicator(
                            semanticsLabel: 'Creando cuenta',
                          ),
                        if (_error case final message?) ...[
                          const SizedBox(height: 16),
                          Semantics(
                            liveRegion: true,
                            child: Text(
                              message,
                              style: TextStyle(color: theme.colorScheme.error),
                            ),
                          ),
                        ],
                        const SizedBox(height: 16),
                        TextFormField(
                          controller: _firstName,
                          enabled: enabled,
                          maxLength: 150,
                          textCapitalization: TextCapitalization.words,
                          textInputAction: TextInputAction.next,
                          decoration: _decoration('Nombres', 'first_name'),
                          validator: (value) =>
                              value == null || value.trim().isEmpty
                              ? 'Escribe los nombres.'
                              : null,
                        ),
                        const SizedBox(height: 16),
                        TextFormField(
                          controller: _lastName,
                          enabled: enabled,
                          maxLength: 150,
                          textCapitalization: TextCapitalization.words,
                          textInputAction: TextInputAction.next,
                          decoration: _decoration('Apellidos', 'last_name'),
                          validator: (value) =>
                              value == null || value.trim().isEmpty
                              ? 'Escribe los apellidos.'
                              : null,
                        ),
                        const SizedBox(height: 16),
                        const Text(
                          'El usuario de acceso se generará automáticamente con el nombre y apellido.',
                        ),
                        const SizedBox(height: 16),
                        TextFormField(
                          controller: _password,
                          enabled: enabled,
                          obscureText: !_showPassword,
                          autocorrect: false,
                          enableSuggestions: false,
                          keyboardType: TextInputType.visiblePassword,
                          textInputAction: TextInputAction.next,
                          decoration:
                              _decoration(
                                'Contraseña inicial',
                                'password',
                              ).copyWith(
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
                                        ? Icons.visibility_off_outlined
                                        : Icons.visibility_outlined,
                                  ),
                                ),
                              ),
                          validator: (value) {
                            if (value == null || value.runes.length < 15)
                              return 'Usa al menos 15 caracteres.';
                            if (value.runes.length > 72)
                              return 'Usa como máximo 72 caracteres.';
                            return null;
                          },
                        ),
                        const SizedBox(height: 8),
                        const Text(
                          'Usa entre 15 y 72 caracteres. Evita contraseñas comunes, '
                          'repeticiones, secuencias y combinaciones predecibles con '
                          'el nombre, apellidos o usuario.',
                        ),
                        const SizedBox(height: 16),
                        TextFormField(
                          controller: _confirmation,
                          enabled: enabled,
                          obscureText: !_showConfirmation,
                          autocorrect: false,
                          enableSuggestions: false,
                          keyboardType: TextInputType.visiblePassword,
                          textInputAction: TextInputAction.done,
                          decoration:
                              _decoration(
                                'Repetir contraseña',
                                'password_confirm',
                              ).copyWith(
                                suffixIcon: IconButton(
                                  tooltip: _showConfirmation
                                      ? 'Ocultar contraseña'
                                      : 'Mostrar contraseña',
                                  onPressed: _busy
                                      ? null
                                      : () => setState(
                                          () => _showConfirmation =
                                              !_showConfirmation,
                                        ),
                                  icon: Icon(
                                    _showConfirmation
                                        ? Icons.visibility_off_outlined
                                        : Icons.visibility_outlined,
                                  ),
                                ),
                              ),
                          validator: (value) => value != _password.text
                              ? 'Las contraseñas no coinciden.'
                              : null,
                        ),
                        const SizedBox(height: 16),
                        Text(
                          _isGuardian
                              ? 'Después podrás vincular esta cuenta a sus alumnas desde la gestión de tutelas.'
                              : 'Después podrás asignar esta cuenta a sus grupos desde Asignaciones docentes.',
                        ),
                        const SizedBox(height: 20),
                        FilledButton(
                          onPressed: enabled ? _save : null,
                          child: const Text('Crear cuenta'),
                        ),
                        if (_needsReview) ...[
                          const SizedBox(height: 8),
                          OutlinedButton(
                            onPressed: () => Navigator.of(context).pop(),
                            child: const Text('Volver a la lista'),
                          ),
                        ],
                      ],
                    ),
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
