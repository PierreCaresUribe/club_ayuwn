import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'activation_code_dialog.dart';
import 'request_id.dart';
import 'api_config.dart';
import 'guardian_phone_field.dart';
import 'account_identity_fields.dart';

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
    this.clientFactory,
  }) : assert(role == 'guardian' || role == 'teacher');
  final String accessToken;
  final String role;
  final http.Client Function()? clientFactory;

  @override
  State<AccountRegistrationPage> createState() =>
      _AccountRegistrationPageState();
}

class _AccountRegistrationPageState extends State<AccountRegistrationPage> {
  final _form = GlobalKey<FormState>();
  final _firstName = TextEditingController();
  final _lastName = TextEditingController();
  final _phone = TextEditingController();
  final _address = TextEditingController();
  final _run = TextEditingController();
  late final http.Client _client;
  final _requestId = newRequestId();
  bool _busy = false;
  bool _forbidden = false;
  bool _needsReview = false;
  String? _error;
  Map<String, String> _fieldErrors = {};

  bool get _isGuardian => widget.role == 'guardian';

  @override
  void initState() {
    super.initState();
    _client = widget.clientFactory?.call() ?? http.Client();
  }

  @override
  void dispose() {
    _firstName.dispose();
    _lastName.dispose();
    _phone.dispose();
    _address.dispose();
    _run.dispose();
    _client.close();
    super.dispose();
  }

  Future<http.Response> _request() async {
    final request =
        http.Request('POST', apiUri('/api/accounts/registro-pendiente/'))
          ..followRedirects = false
          ..headers['Authorization'] = 'Bearer ${widget.accessToken}'
          ..headers['Content-Type'] = 'application/json; charset=UTF-8'
          ..body = jsonEncode({
            'request_id': _requestId,
            'role': widget.role,
            'first_name': _firstName.text.trim(),
            'last_name': _lastName.text.trim(),
            'contact_phone': guardianPhonePayload(_phone.text),
            'contact_address': _address.text.trim(),
            'run': _run.text.trim(),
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
            'is_active': final bool active,
            'account_state': final String state,
          }
          when id > 0 &&
              username.isNotEmpty &&
              role == widget.role &&
              const {
                'pending_activation',
                'active',
                'inactive',
              }.contains(state)) {
        final activation = ActivationCodeData.read(body['activation']);
        if (response.statusCode == 201 &&
            (activation == null || active || state != 'pending_activation')) {
          throw const FormatException();
        }
        if (response.statusCode == 200 && activation != null)
          throw const FormatException();
        if (!mounted) return;
        if (activation != null) {
          await showActivationCodeDialog(
            context,
            username: username,
            activation: activation,
          );
        } else {
          await showDialog<void>(
            context: context,
            barrierDismissible: false,
            builder: (dialogContext) => AlertDialog(
              title: const Text('La cuenta ya estaba registrada'),
              content: Text(
                state == 'pending_activation'
                    ? 'Usuario: $username\n\nEl código se mostró al crear la cuenta. Si aún debes entregarlo, genera uno nuevo desde Cuentas y acceso.'
                    : 'Usuario: $username\n\nPuedes consultar el estado de la cuenta en Cuentas y acceso.',
              ),
              actions: [
                FilledButton(
                  onPressed: () => Navigator.of(dialogContext).pop(),
                  child: const Text('Volver a la lista'),
                ),
              ],
            ),
          );
        }
        if (mounted) Navigator.of(context).pop('created:$username');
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
      if (mounted)
        setState(
          () => _error = 'El servidor tardó demasiado. Puedes reintentar este mismo envío.',
        );
    } on http.ClientException {
      if (mounted)
        setState(
          () => _error =
              'No se pudo conectar. Puedes reintentar este mismo envío.',
        );
    } on FormatException {
      if (mounted)
        setState(() {
          _needsReview = true;
          _error = 'No se pudo confirmar el resultado. Revisa la lista antes de crear otra cuenta.';
        });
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
    return PopScope(
      canPop: !_busy,
      child: Scaffold(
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
                          Text(
                            'Cuenta pendiente de activación',
                            style: theme.textTheme.titleLarge,
                          ),
                          const SizedBox(height: 12),
                          const Text(
                            'Verifica la identidad antes de crear la cuenta. Se generará un usuario y un código temporal para entregar presencialmente.',
                          ),
                          const SizedBox(height: 20),
                          if (_busy)
                            const LinearProgressIndicator(
                              semanticsLabel: 'Creando cuenta',
                            ),
                          if (_error case final message?)
                            Padding(
                              padding: const EdgeInsets.symmetric(vertical: 16),
                              child: Semantics(
                                liveRegion: true,
                                child: Text(
                                  message,
                                  style: TextStyle(
                                    color: theme.colorScheme.error,
                                  ),
                                ),
                              ),
                            ),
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
                            textInputAction: TextInputAction.done,
                            onFieldSubmitted: (_) => _save(),
                            decoration: _decoration('Apellidos', 'last_name'),
                            validator: (value) =>
                                value == null || value.trim().isEmpty
                                ? 'Escribe los apellidos.'
                                : null,
                          ),
                          const SizedBox(height: 16),
                          const Text(
                            'La persona elegirá su propia contraseña al activar la cuenta.',
                          ),
                          ...[
                            const SizedBox(height: 16),
                            GuardianPhoneField(
                              controller: _phone,
                              enabled: enabled,
                              error: _fieldErrors['contact_phone'],
                            ),
                            const SizedBox(height: 16),
                            AccountIdentityFields(
                              address: _address,
                              run: _run,
                              enabled: enabled,
                              errors: _fieldErrors,
                            ),
                          ],
                          const SizedBox(height: 20),
                          FilledButton.icon(
                            onPressed: enabled ? _save : null,
                            icon: const Icon(Icons.person_add_outlined),
                            label: const Text('Crear cuenta y código'),
                          ),
                          if (_needsReview)
                            Padding(
                              padding: const EdgeInsets.only(top: 8),
                              child: OutlinedButton(
                                onPressed: () => Navigator.of(context).pop(),
                                child: const Text('Volver a la lista'),
                              ),
                            ),
                        ],
                      ),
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
