import 'package:flutter/material.dart';

import 'request_id.dart';

typedef TransferCall = Future<Map<String, dynamic>> Function(
  String,
  String, [
  Map<String, Object?>?,
]);

class TransferFailure implements Exception {
  const TransferFailure(this.status);
  final int status;
}

class BankTransferDialog extends StatefulWidget {
  const BankTransferDialog({
    super.key,
    required this.charge,
    required this.call,
    required this.remember,
    this.draft,
    this.receiptId,
  });
  final Map<String, dynamic> charge;
  final TransferCall call;
  final ValueChanged<Map<String, Object?>?> remember;
  final Map<String, Object?>? draft;
  final String? receiptId;

  @override
  State<BankTransferDialog> createState() => _BankTransferDialogState();
}

class _BankTransferDialogState extends State<BankTransferDialog> {
  final _reference = TextEditingController();
  final _form = GlobalKey<FormState>();
  Map<String, Object?>? _body;
  Map<String, dynamic>? _result;
  DateTime? _today, _received;
  bool _busy = false,
      _canRegister = false,
      _verified = false,
      _denied = false,
      _conflict = false;
  String? _error, _message;
  String get _kind => widget.charge['kind'] ?? 'monthly';
  String get _path =>
      '/api/cobros/$_kind/${widget.charge['id']}/transferencia/';
  bool get _active => mounted && (ModalRoute.of(context)?.isCurrent ?? false);
  String _date(DateTime value) =>
      '${value.year.toString().padLeft(4, '0')}-${value.month.toString().padLeft(2, '0')}-${value.day.toString().padLeft(2, '0')}';
  String _display(String value) => value.split('-').reversed.join('/');

  @override
  void initState() {
    super.initState();
    _body = widget.draft == null
        ? null
        : Map<String, Object?>.from(widget.draft!);
    if (_body != null) {
      _reference.text = _body!['reference'] as String;
      _received = DateTime.parse(_body!['received_on'] as String);
      _verified = _body!['verified_received'] == true;
    }
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_active) _run(_load);
    });
  }

  @override
  void dispose() {
    _reference.dispose();
    _body = null;
    super.dispose();
  }

  void _accept(Map<String, dynamic> data) {
    final row = data['transfer'];
    if (row is! Map<String, dynamic> ||
        row['id'] is! String ||
        !RegExp(r'^[0-9a-fA-F-]{36}$').hasMatch(row['id']) ||
        row['charge_id'] != widget.charge['id'] ||
        row['kind'] != _kind ||
        row['amount'] != widget.charge['amount'] ||
        row['currency'] != 'CLP' ||
        row['method'] != 'bank_transfer' ||
        row['is_test'] != true ||
        row['reference'] is! String ||
        row['received_on'] is! String ||
        row['verified_at_display'] is! String ||
        (widget.receiptId != null && row['id'] != widget.receiptId) ||
        (_body != null &&
            (row['reference'] != _body!['reference'] ||
                row['received_on'] != _body!['received_on']))) {
      throw const FormatException();
    }
    if (!_active) return;
    setState(() {
      _result = Map<String, dynamic>.from(row);
      _body = null;
    });
    widget.remember(null);
  }

  Future<void> _load() async {
    if (widget.receiptId != null) {
      final data = await widget.call(
        'GET',
        '/api/pagos/transferencias/${widget.receiptId}/',
      );
      if (_active) _accept(data);
      return;
    }
    final data = await widget.call('GET', _path);
    if (!_active) return;
    final charge = data['charge'];
    if (charge is! Map<String, dynamic> ||
        charge['id'] != widget.charge['id'] ||
        charge['kind'] != _kind ||
        charge['amount'] != widget.charge['amount'] ||
        data['can_register'] is! bool ||
        data['message'] is! String ||
        data['server_date'] is! String ||
        !RegExp(r'^\d{4}-\d{2}-\d{2}$').hasMatch(data['server_date'])) {
      throw const FormatException();
    }
    final today = DateTime.parse(data['server_date']);
    setState(() {
      _today = today;
      _received ??= today;
      _canRegister = data['can_register'];
      _message = data['message'];
    });
  }

  Future<void> _submit() async {
    if (_body == null) {
      if (!_form.currentState!.validate() || !_verified) {
        if (!_verified)
          setState(
            () => _error = 'Confirma que verificaste el ingreso en los movimientos bancarios.',
          );
        return;
      }
      _body = {
        'request_id': newRequestId(),
        'amount': widget.charge['amount'],
        'reference': _reference.text.trim(),
        'received_on': _date(_received!),
        'verified_received': true,
      };
      widget.remember(Map<String, Object?>.from(_body!));
    }
    final result = await widget.call('POST', _path, _body);
    if (_active) _accept(result);
  }

  Future<void> _run(Future<void> Function() work) async {
    if (_busy || !_active) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await work();
    } catch (error) {
      if (!_active) return;
      final status = error is TransferFailure ? error.status : null;
      if (status == 401 || status == 403 || status == 404) {
        _denied = true;
        _body = null;
        _result = null;
        _reference.clear();
        widget.remember(null);
      } else if (status == 400) {
        _body = null;
        widget.remember(null);
      } else if (status == 409) {
        _conflict = true;
      }
      setState(
        () => _error = _denied
            ? 'Ya no tienes autorización para este registro.'
            : status == 409
            ? 'El cobro o la operación requieren revisión. Cierra y actualiza antes de continuar.'
            : status == 400
            ? 'Revisa la referencia, la fecha y la verificación del ingreso.'
            : _body != null
            ? 'No pudimos confirmar el registro. Reintenta el mismo envío; conservamos su identificador.'
            : 'No pudimos cargar los datos. Vuelve a intentarlo.',
      );
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final frozen = _busy || _body != null || _denied || _conflict;
    final result = _result;
    return AlertDialog(
      title: Text(
        widget.receiptId != null || result != null
            ? 'Transferencia registrada'
            : 'Registrar transferencia',
      ),
      scrollable: true,
      content: SizedBox(
        width: 420,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (!_denied) ...[
              const Text(
                'Prototipo · Registro de prueba. No se realiza ningún pago desde esta pantalla.',
              ),
              const SizedBox(height: 16),
              Text(
                widget.charge['student_name'],
                style: Theme.of(context).textTheme.titleMedium,
              ),
              const SizedBox(height: 8),
              Text('Monto completo: \$${widget.charge['amount']} CLP'),
              const SizedBox(height: 16),
              if (result != null) ...[
                const Text(
                  'Confirmada por Administración',
                  style: TextStyle(fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 12),
                Text('Referencia: ${result['reference']}'),
                Text('Recepción: ${_display(result['received_on'])}'),
                Text('Registrado: ${result['verified_at_display']}'),
              ] else if (widget.receiptId == null &&
                  _today != null &&
                  _canRegister)
                Form(
                  key: _form,
                  child: Column(
                    children: [
                      TextFormField(
                        controller: _reference,
                        enabled: !frozen,
                        maxLength: 100,
                        decoration: const InputDecoration(
                          labelText: 'Referencia bancaria',
                          helperText: 'Identificador del movimiento; no ingreses números de cuenta completos.',
                          helperMaxLines: 3,
                        ),
                        validator: (value) =>
                            RegExp(r'^[A-Za-z0-9][A-Za-z0-9 ./_-]{0,99}$')
                                .hasMatch(value?.trim() ?? '')
                            ? null
                            : 'Ingresa una referencia bancaria válida.',
                      ),
                      const SizedBox(height: 12),
                      OutlinedButton.icon(
                        icon: const Icon(Icons.calendar_month),
                        label: Text('Recibida: ${_display(_date(_received!))}'),
                        onPressed: frozen
                            ? null
                            : () async {
                                final value = await showDatePicker(
                                  context: context,
                                  initialDate: _received!.isAfter(_today!)
                                      ? _today!
                                      : _received!,
                                  firstDate: DateTime(1900),
                                  lastDate: _today!,
                                );
                                if (mounted && value != null)
                                  setState(() => _received = value);
                              },
                      ),
                      const SizedBox(height: 12),
                      CheckboxListTile(
                        contentPadding: EdgeInsets.zero,
                        value: _verified,
                        onChanged: frozen
                            ? null
                            : (value) =>
                                  setState(() => _verified = value == true),
                        title: const Text(
                          'Verifiqué la recepción en los movimientos de la cuenta del club.',
                        ),
                        subtitle: const Text(
                          'Una imagen de comprobante por sí sola no acredita el ingreso.',
                        ),
                      ),
                    ],
                  ),
                ),
              if (result == null && _message?.isNotEmpty == true)
                Text(_message!),
            ],
            if (_busy)
              const Padding(
                padding: EdgeInsets.only(top: 16),
                child: LinearProgressIndicator(),
              ),
            if (_error != null)
              Padding(
                padding: const EdgeInsets.only(top: 16),
                child: Text(
                  _error!,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
              ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context, result != null),
          child: Text(result != null ? 'Cerrar' : 'Volver'),
        ),
        if (!_denied && !_conflict && result == null)
          if (_today == null)
            TextButton(
              onPressed: _busy ? null : () => _run(_load),
              child: const Text('Cargar datos'),
            )
          else if (_canRegister)
            FilledButton(
              onPressed: _busy ? null : () => _run(_submit),
              child: Text(
                _body != null
                    ? 'Reintentar el mismo registro'
                    : 'Confirmar transferencia verificada',
              ),
            ),
      ],
    );
  }
}
