import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'activation_code_dialog.dart';
import 'api_config.dart';
import 'request_id.dart';

class StudentAccountPage extends StatefulWidget {
  const StudentAccountPage({
    super.key,
    required this.accessToken,
    required this.studentId,
    this.clientFactory,
  });
  final String accessToken;
  final int studentId;
  final http.Client Function()? clientFactory;
  @override
  State<StudentAccountPage> createState() => _StudentAccountPageState();
}

class _StudentAccountPageState extends State<StudentAccountPage> {
  late final http.Client _client;
  final _requestId = newRequestId();
  Map<String, dynamic>? _data;
  bool _busy = true, _verified = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _client = widget.clientFactory?.call() ?? http.Client();
    _load();
  }

  @override
  void dispose() {
    _client.close();
    super.dispose();
  }

  Future<http.Response> _request(String method) async {
    final request =
        http.Request(method, apiUri('/api/alumnas/${widget.studentId}/cuenta/'))
          ..followRedirects = false
          ..headers['Authorization'] = 'Bearer ${widget.accessToken}';
    if (method == 'POST') {
      request.headers['Content-Type'] = 'application/json';
      request.body = jsonEncode({
        'request_id': _requestId,
        'identity_verified': _verified,
      });
    }
    return _client
        .send(request)
        .then(http.Response.fromStream)
        .timeout(const Duration(seconds: 15));
  }

  Future<void> _load() async {
    if (mounted)
      setState(() {
        _busy = true;
        _error = null;
        _data = null;
      });
    try {
      final r = await _request('GET');
      if (!mounted) return;
      if (r.statusCode == 401) {
        Navigator.of(context).pop(true);
        return;
      }
      if (r.statusCode != 200) throw const FormatException();
      final body = jsonDecode(utf8.decode(r.bodyBytes));
      if (body is! Map<String, dynamic> ||
          body['student_name'] is! String ||
          body['can_create'] is! bool)
        throw const FormatException();
      setState(() {
        _data = body;
        _busy = false;
      });
    } on TimeoutException {
      _fail('El servidor tardó demasiado. Vuelve a intentar.');
    } on http.ClientException {
      _fail('No se pudo conectar al servidor.');
    } on FormatException {
      _fail('No se pudo consultar esta cuenta.');
    }
  }

  void _fail(String text) {
    if (mounted)
      setState(() {
        _busy = false;
        _error = text;
      });
  }

  Future<void> _create() async {
    if (_busy || !_verified || _data?['can_create'] != true) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final r = await _request('POST');
      if (!mounted) return;
      if (r.statusCode == 401) {
        Navigator.of(context).pop(true);
        return;
      }
      if (r.statusCode != 200 && r.statusCode != 201) {
        _fail(
          r.statusCode == 409
              ? 'La cuenta ya existe o el registro cambió. Actualiza antes de continuar.'
              : 'No se pudo crear la cuenta. Revisa su matrícula y tus permisos.',
        );
        return;
      }
      final body = jsonDecode(utf8.decode(r.bodyBytes));
      if (body is! Map<String, dynamic> ||
          body['username'] is! String ||
          body['role'] != 'student')
        throw const FormatException();
      final activation = ActivationCodeData.read(body['activation']);
      if (r.statusCode == 201 && activation == null)
        throw const FormatException();
      if (activation != null) {
        await showActivationCodeDialog(
          context,
          username: body['username'] as String,
          activation: activation,
        );
      }
      if (mounted) await _load();
    } on TimeoutException {
      _fail(
        'La respuesta tardó demasiado. Puedes reintentar el mismo envío; no se creará otra cuenta.',
      );
    } on http.ClientException {
      _fail(
        'No se pudo confirmar el registro. Puedes reintentar el mismo envío.',
      );
    } on FormatException {
      _fail(
        'No se pudo comprobar la respuesta. Actualiza la cuenta antes de continuar.',
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final data = _data, account = _data?['account'];
    return Scaffold(
      appBar: AppBar(
        title: const Text('Cuenta de alumna'),
        actions: [
          IconButton(
            tooltip: 'Actualizar',
            onPressed: _busy ? null : _load,
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: Align(
        alignment: Alignment.topCenter,
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 600),
          child: ListView(
            padding: const EdgeInsets.all(20),
            children: [
              if (_busy) const LinearProgressIndicator(),
              if (_error != null)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 16),
                  child: Text(
                    _error!,
                    style: TextStyle(
                      color: Theme.of(context).colorScheme.error,
                    ),
                  ),
                ),
              if (data != null) ...[
                Text(
                  data['student_name'] as String,
                  style: Theme.of(context).textTheme.headlineSmall,
                ),
                const SizedBox(height: 20),
                const Text(
                  'La cuenta permite consultar su propia ficha, horarios, notas y avisos. No permite editar ni realizar pagos.',
                ),
                const SizedBox(height: 20),
                if (account is Map) ...[
                  SelectableText('Usuario: ${account['username']}'),
                  const SizedBox(height: 12),
                  Text(switch (account['state']) {
                    'pending_activation' => 'Pendiente de activación',
                    'active' => 'Activa',
                    _ => 'Desactivada',
                  }),
                  const SizedBox(height: 16),
                  const Text(
                    'Los nuevos códigos, la recuperación y la activación o desactivación del acceso se gestionan en Gestión → Cuentas y acceso → Alumnas.',
                  ),
                ] else if (data['can_create'] == true) ...[
                  CheckboxListTile(
                    value: _verified,
                    onChanged: _busy
                        ? null
                        : (value) => setState(() => _verified = value ?? false),
                    contentPadding: EdgeInsets.zero,
                    title: const Text(
                      'Identidad verificada para entregar el código de acceso',
                    ),
                  ),
                  const SizedBox(height: 16),
                  FilledButton.icon(
                    onPressed: _busy || !_verified ? null : _create,
                    icon: const Icon(Icons.person_add_outlined),
                    label: const Text('Crear cuenta y código'),
                  ),
                ] else
                  const Text(
                    'Se necesita una matrícula vigente para crear la cuenta.',
                  ),
              ] else if (!_busy)
                FilledButton(onPressed: _load, child: const Text('Reintentar')),
            ],
          ),
        ),
      ),
    );
  }
}
