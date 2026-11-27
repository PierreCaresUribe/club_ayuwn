import 'dart:async';

import 'package:flutter/material.dart';

import 'guardian_phone_field.dart';
import 'account_identity_fields.dart';
import 'request_id.dart';

class GuardianContactFailure implements Exception {
  const GuardianContactFailure(this.status);
  final int status;
}

class GuardianContactDialog extends StatefulWidget {
  const GuardianContactDialog({
    super.key,
    required this.name,
    required this.load,
    required this.save,
  });
  final String name;
  final Future<Map<String, dynamic>> Function() load;
  final Future<Map<String, dynamic>> Function(Map<String, Object>) save;
  @override
  State<GuardianContactDialog> createState() => _GuardianContactDialogState();
}

class _GuardianContactDialogState extends State<GuardianContactDialog> {
  final _form = GlobalKey<FormState>();
  final _phone = TextEditingController();
  final _address = TextEditingController();
  final _run = TextEditingController();
  bool _busy = true, _loaded = false;
  int _revision = 0;
  Map<String, Object>? _draft;
  String? _error;
  @override
  void initState() {
    super.initState();
    unawaited(_load());
  }

  @override
  void dispose() {
    _phone.dispose();
    _address.dispose();
    _run.dispose();
    super.dispose();
  }

  void _failure(Object error) {
    if (!mounted) return;
    if (error is GuardianContactFailure && [401, 403].contains(error.status)) {
      Navigator.pop(context, error.status);
      return;
    }
    setState(() {
      if (error is GuardianContactFailure && error.status == 400) {
        _draft = null;
        _error = 'Revisa el celular y el RUN, incluido su dígito verificador. Puede existir otra cuenta del mismo rol con ese RUN.';
      } else if (error is GuardianContactFailure && error.status == 409) {
        _loaded = false;
        _draft = null;
        _error = 'El contacto cambió. Recarga antes de guardar.';
      } else {
        _error =
            'No pudimos confirmar la operación. Puedes volver a intentarlo.';
      }
    });
  }

  Future<void> _load() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final value = await widget.load();
      if (!mounted) return;
      if (value['contact_phone'] is! String ||
          value['revision'] is! int ||
          value['revision'] < 0)
        throw const FormatException();
      _phone.text = guardianPhoneDisplay(value['contact_phone']);
      if ((value['contact_address'] != null &&
              value['contact_address'] is! String) ||
          (value['run'] != null && value['run'] is! String))
        throw const FormatException();
      _address.text = value['contact_address'] as String? ?? '';
      _run.text = value['run'] as String? ?? '';
      setState(() {
        _revision = value['revision'];
        _loaded = true;
        _draft = null;
      });
    } catch (e) {
      _failure(e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _save() async {
    if (_busy || !_loaded || !_form.currentState!.validate()) return;
    _draft ??= {
      'request_id': newRequestId(),
      'revision': _revision,
      'contact_phone': guardianPhonePayload(_phone.text),
      'contact_address': _address.text.trim(),
      'run': _run.text.trim(),
    };
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final value = await widget.save(_draft!);
      if (value['contact_phone'] is! String || value['revision'] is! int)
        throw const FormatException();
      if (mounted) Navigator.pop(context, 200);
    } catch (e) {
      _failure(e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Datos de contacto e identidad'),
    content: SingleChildScrollView(
      child: Form(
        key: _form,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(widget.name),
            const SizedBox(height: 16),
            if (_busy) const LinearProgressIndicator(),
            if (_loaded) ...[
              GuardianPhoneField(
                controller: _phone,
                enabled: !_busy && _draft == null,
              ),
              const SizedBox(height: 16),
              AccountIdentityFields(
                address: _address,
                run: _run,
                enabled: !_busy && _draft == null,
              ),
            ],
            if (_error != null)
              Padding(
                padding: const EdgeInsets.only(top: 12),
                child: Text(
                  _error!,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
              ),
          ],
        ),
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: const Text('Cerrar'),
      ),
      if (_loaded)
        FilledButton(
          onPressed: _busy ? null : _save,
          child: Text(_draft == null ? 'Guardar datos' : 'Reintentar guardado'),
        )
      else
        TextButton(
          onPressed: _busy ? null : _load,
          child: const Text('Recargar contacto'),
        ),
    ],
  );
}
