import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'charge_status_badge.dart';
import 'request_id.dart';

String _money(int amount) =>
    '\$${'$amount'.replaceAllMapped(RegExp(r'\B(?=(\d{3})+(?!\d))'), (_) => '.')} CLP';
String _day(DateTime day) =>
    '${day.year.toString().padLeft(4, '0')}-${day.month.toString().padLeft(2, '0')}-${day.day.toString().padLeft(2, '0')}';
DateTime _date(dynamic text) {
  if (text is! String) throw const FormatException();
  final parsed = DateTime.tryParse(text);
  if (parsed == null || _day(parsed) != text) throw const FormatException();
  return parsed;
}

class _Failure implements Exception {
  const _Failure(this.status, this.message);
  final int status;
  final String message;
}

class FlowExcessPage extends StatefulWidget {
  const FlowExcessPage({
    super.key,
    required this.accessToken,
    required this.orderId,
    this.clientFactory,
  });
  final String accessToken, orderId;
  final http.Client Function()? clientFactory;
  @override
  State<FlowExcessPage> createState() => _FlowExcessPageState();
}

class _FlowExcessPageState extends State<FlowExcessPage> {
  late final http.Client _client;
  Map<String, dynamic>? _data;
  Map<String, Object?>? _reviewDraft, _refundDraft;
  String? _error;
  bool _busy = false;
  int _reviewPage = 1, _refundPage = 1;
  String get _base => '/api/pagos/flow/${widget.orderId}/conciliacion/';
  @override
  void initState() {
    super.initState();
    _client = widget.clientFactory?.call() ?? http.Client();
    _load();
  }

  @override
  void dispose() {
    _client.close();
    _data = null;
    _reviewDraft = _refundDraft = null;
    super.dispose();
  }

  Future<Map<String, dynamic>> _call(
    String method,
    String path, [
    Map<String, Object?>? body,
  ]) async {
    final request = http.Request(method, apiUri(path))
      ..followRedirects = false
      ..headers['Authorization'] = 'Bearer ${widget.accessToken}';
    if (body != null) {
      request.headers['Content-Type'] = 'application/json';
      request.body = jsonEncode(body);
    }
    final response = await _client
        .send(request)
        .then(http.Response.fromStream)
        .timeout(const Duration(seconds: 20));
    if ({401, 403, 404}.contains(response.statusCode))
      throw _Failure(
        response.statusCode,
        'No tienes permiso para consultar este caso.',
      );
    final decoded = jsonDecode(utf8.decode(response.bodyBytes));
    if (!{200, 201}.contains(response.statusCode)) {
      var message = 'No pudimos confirmar la operación. Puedes reintentar.';
      if ({400, 409}.contains(response.statusCode) &&
          decoded is Map &&
          decoded.isNotEmpty) {
        final first = decoded.values.first;
        if (first is String) message = first;
        if (first is List && first.isNotEmpty && first.first is String)
          message = first.first;
      }
      throw _Failure(response.statusCode, message);
    }
    if (decoded is! Map<String, dynamic>) throw const FormatException();
    return decoded;
  }

  void _validate(Map<String, dynamic> value) {
    if (value['id'] != widget.orderId ||
        value['amount'] is! int ||
        value['amount'] <= 0 ||
        value['currency'] != 'CLP' ||
        value['student_name'] is! String ||
        value['concept'] is! String ||
        value['flow_order_number'] is! String ||
        !{'sandbox', 'production'}.contains(value['environment']) ||
        value['is_test'] != (value['environment'] == 'sandbox'))
      throw const FormatException();
    final summary = value['summary'];
    if (summary is! Map ||
        summary['refunded_amount'] is! int ||
        summary['refunded_amount'] < 0 ||
        summary['refunded_amount'] > value['amount'] ||
        summary['remaining_amount'] !=
            value['amount'] - summary['refunded_amount'] ||
        summary['closed'] != (summary['remaining_amount'] == 0) ||
        summary['status_name'] is! String)
      throw const FormatException();
    if (_date(value['confirmed_on']).isAfter(_date(value['server_date'])))
      throw const FormatException();
    for (final key in ['reviews', 'refunds']) {
      final history = value[key];
      if (history is! Map ||
          history['results'] is! List ||
          history['page'] is! int ||
          history['page'] < 1 ||
          history['has_next'] is! bool ||
          history['count'] is! int ||
          history['count'] < 0)
        throw const FormatException();
      for (final row in history['results']) {
        if (row is! Map || row['recorded_at_display'] is! String)
          throw const FormatException();
        if (key == 'reviews' && row['note'] is! String)
          throw const FormatException();
        if (key == 'refunds' &&
            (row['amount'] is! int ||
                row['amount'] <= 0 ||
                row['reference'] is! String ||
                row['reason'] is! String))
          throw const FormatException();
      }
    }
  }

  Future<void> _load() async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _data = null;
      _error = null;
    });
    try {
      final value = await _call(
        'GET',
        '$_base?review_page=$_reviewPage&refund_page=$_refundPage',
      );
      _validate(value);
      if (mounted) setState(() => _data = value);
    } catch (error) {
      if (!mounted) return;
      if (error is _Failure && error.status == 401) {
        _reviewDraft = _refundDraft = null;
        Navigator.pop(context, true);
        return;
      }
      setState(() {
        if (error is _Failure && {403, 404}.contains(error.status))
          _reviewDraft = _refundDraft = null;
        _error = error is _Failure && {403, 404}.contains(error.status)
            ? 'No tienes permiso para consultar este caso.'
            : error is _Failure
            ? error.message
            : 'No pudimos confirmar la consulta. Vuelve a intentarlo.';
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _command(bool refund) async {
    final snapshot = _data;
    if (_busy || snapshot == null) return;
    final result = await showDialog<int>(
      context: context,
      builder: (_) => _CommandDialog(
        data: snapshot,
        refund: refund,
        draft: refund ? _refundDraft : _reviewDraft,
        remember: (draft) {
          if (mounted) {
            if (refund) {
              _refundDraft = draft;
            } else {
              _reviewDraft = draft;
            }
          }
        },
        call: (body) => _call(
          'POST',
          '$_base${refund ? 'devoluciones' : 'revisiones'}/',
          body,
        ),
      ),
    );
    if (!mounted) return;
    if (result == 401) {
      _data = null;
      _reviewDraft = _refundDraft = null;
      Navigator.pop(context, true);
      return;
    }
    if (result == 403) {
      setState(() {
        _data = null;
        _reviewDraft = _refundDraft = null;
        _error = 'Tu cuenta ya no puede consultar este caso.';
      });
      return;
    }
    _reviewPage = _refundPage = 1;
    await _load();
  }

  Widget _history(String key, String title) {
    final history = _data![key] as Map;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(title, style: Theme.of(context).textTheme.titleMedium),
        if ((history['results'] as List).isEmpty)
          const Padding(
            padding: EdgeInsets.symmetric(vertical: 12),
            child: Text('Sin registros.'),
          ),
        for (final row in history['results'])
          Card.outlined(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  if (key == 'reviews')
                    Text(row['note'])
                  else ...[
                    Text(_money(row['amount'])),
                    Text('Reembolso Flow: ${row['reference']}'),
                    Text('Fecha efectiva: ${row['refunded_on']}'),
                    Text(row['reason']),
                  ],
                  const SizedBox(height: 8),
                  Text('Administración · ${row['recorded_at_display']}'),
                ],
              ),
            ),
          ),
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            TextButton(
              onPressed: _busy || history['page'] == 1
                  ? null
                  : () {
                      if (key == 'reviews') {
                        _reviewPage--;
                      } else {
                        _refundPage--;
                      }
                      _load();
                    },
              child: const Text('Anterior'),
            ),
            Text('Página ${history['page']}'),
            TextButton(
              onPressed: _busy || history['has_next'] != true
                  ? null
                  : () {
                      if (key == 'reviews') {
                        _reviewPage++;
                      } else {
                        _refundPage++;
                      }
                      _load();
                    },
              child: const Text('Siguiente'),
            ),
          ],
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final data = _data;
    return Scaffold(
      appBar: AppBar(title: const Text('Conciliar pago excedente')),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          if (_busy) const LinearProgressIndicator(),
          if (_error != null)
            Text(
              _error!,
              style: TextStyle(color: Theme.of(context).colorScheme.error),
            ),
          if (data != null) ...[
            Text(
              data['student_name'],
              style: Theme.of(context).textTheme.headlineSmall,
            ),
            const SizedBox(height: 8),
            Text(data['concept']),
            Text('Orden Flow: ${data['flow_order_number']}'),
            const SizedBox(height: 16),
            ChargeStatusBadge(
              status: data['summary']['closed'] ? 'paid' : 'pending',
              label: data['summary']['status_name'],
            ),
            const SizedBox(height: 16),
            Card.outlined(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('Pago excedente recibido: ${_money(data['amount'])}'),
                    Text(
                      'Devoluciones registradas: ${_money(data['summary']['refunded_amount'])}',
                    ),
                    Text(
                      'Pendiente de devolver: ${_money(data['summary']['remaining_amount'])}',
                    ),
                    const SizedBox(height: 12),
                    Text(
                      data['is_test']
                          ? 'Entorno de prueba · Flow Sandbox.'
                          : 'Pago real · Flow.',
                    ),
                    const Text(
                      'Este importe no se suma como otro abono a la deuda. Las devoluciones se realizan y verifican en Flow; aquí solo se deja constancia.',
                    ),
                  ],
                ),
              ),
            ),
            if (data['summary']['closed'] != true) ...[
              const SizedBox(height: 12),
              OutlinedButton(
                onPressed: _busy ? null : () => _command(false),
                child: const Text('Registrar seguimiento'),
              ),
              const SizedBox(height: 8),
              FilledButton(
                onPressed: _busy ? null : () => _command(true),
                child: const Text('Registrar devolución verificada'),
              ),
            ],
            const SizedBox(height: 24),
            _history('reviews', 'Seguimiento administrativo'),
            const SizedBox(height: 16),
            _history('refunds', 'Devoluciones del excedente'),
          ],
          const SizedBox(height: 16),
          OutlinedButton.icon(
            onPressed: _busy ? null : _load,
            icon: const Icon(Icons.refresh),
            label: const Text('Actualizar caso'),
          ),
        ],
      ),
    );
  }
}

class _CommandDialog extends StatefulWidget {
  const _CommandDialog({
    required this.data,
    required this.refund,
    required this.call,
    required this.remember,
    this.draft,
  });
  final Map<String, dynamic> data;
  final bool refund;
  final Future<Map<String, dynamic>> Function(Map<String, Object?>) call;
  final ValueChanged<Map<String, Object?>?> remember;
  final Map<String, Object?>? draft;
  @override
  State<_CommandDialog> createState() => _CommandDialogState();
}

class _CommandDialogState extends State<_CommandDialog> {
  final _form = GlobalKey<FormState>();
  final _amount = TextEditingController(),
      _reference = TextEditingController(),
      _reason = TextEditingController();
  late DateTime _dateValue;
  bool _verified = false, _busy = false;
  String? _error;
  Map<String, Object?>? _draft;
  bool get _editable => !_busy && _draft == null;
  @override
  void initState() {
    super.initState();
    _draft = widget.draft;
    _dateValue = _date(widget.data['server_date']);
    if (_draft != null) {
      _reason.text = (_draft![widget.refund ? 'reason' : 'note']) as String;
      if (widget.refund) {
        _amount.text = '${_draft!['amount']}';
        _reference.text = _draft!['reference'] as String;
        _dateValue = _date(_draft!['refunded_on']);
        _verified = true;
      }
    }
  }

  @override
  void dispose() {
    _amount.dispose();
    _reference.dispose();
    _reason.dispose();
    super.dispose();
  }

  Future<void> _pickDate() async {
    final day = await showDatePicker(
      context: context,
      initialDate: _dateValue,
      firstDate: _date(widget.data['confirmed_on']),
      lastDate: _date(widget.data['server_date']),
      initialEntryMode: DatePickerEntryMode.calendarOnly,
    );
    if (mounted && day != null) setState(() => _dateValue = day);
  }

  Future<void> _submit() async {
    if (_busy || !_form.currentState!.validate()) return;
    if (widget.refund && !_verified) {
      setState(
        () => _error =
            'Confirma que verificaste la devolución completada en Flow.',
      );
      return;
    }
    _draft ??= {
      'request_id': newRequestId(),
      if (widget.refund) ...{
        'amount': int.parse(_amount.text),
        'expected_refunded_amount': widget.data['summary']['refunded_amount'],
        'reference': _reference.text.trim(),
        'refunded_on': _day(_dateValue),
        'reason': _reason.text.trim(),
        'verified_completed': true,
      } else
        'note': _reason.text.trim(),
    };
    widget.remember(_draft);
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final value = await widget.call(_draft!);
      final record = value[widget.refund ? 'refund' : 'review'];
      if (value['id'] != widget.data['id'] ||
          value['replayed'] is! bool ||
          record is! Map ||
          (widget.refund
              ? record['amount'] != _draft!['amount'] ||
                    record['reference'] != _draft!['reference']
              : record['note'] != _draft!['note']))
        throw const FormatException();
      widget.remember(null);
      if (mounted) Navigator.pop(context, 200);
    } catch (error) {
      if (!mounted) return;
      if (error is _Failure && {401, 403}.contains(error.status)) {
        Navigator.pop(context, error.status);
        return;
      }
      setState(() {
        if (error is _Failure && {400, 409}.contains(error.status)) {
          _draft = null;
          widget.remember(null);
        }
        _error = error is _Failure
            ? error.message
            : 'No pudimos confirmar el registro. Reintenta el mismo envío.';
      });
      if (error is _Failure && error.status == 409) {
        setState(() => _busy = false);
        await showDialog<void>(
          context: context,
          builder: (context) => AlertDialog(
            title: const Text('Actualiza el caso'),
            content: Text(error.message),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(context),
                child: const Text('Entendido'),
              ),
            ],
          ),
        );
        if (mounted) Navigator.pop(context, 409);
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(
      widget.refund
          ? 'Registrar devolución verificada'
          : 'Registrar seguimiento',
    ),
    scrollable: true,
    content: SizedBox(
      width: 440,
      child: Form(
        key: _form,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (_busy) const LinearProgressIndicator(),
            if (widget.refund) ...[
              const Text(
                'Registra únicamente una devolución ya completada y verificada en Flow para esta orden. No se enviará dinero desde la app.',
              ),
              const SizedBox(height: 16),
              TextFormField(
                key: const ValueKey('excess-refund-amount'),
                controller: _amount,
                enabled: _editable,
                keyboardType: TextInputType.number,
                inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                decoration: const InputDecoration(
                  labelText: 'Monto devuelto en CLP',
                ),
                validator: (text) {
                  final value = int.tryParse(text ?? '');
                  return value == null ||
                          value < 1 ||
                          value > widget.data['summary']['remaining_amount']
                      ? 'Ingresa un monto dentro del saldo del excedente.'
                      : null;
                },
              ),
              const SizedBox(height: 16),
              TextFormField(
                key: const ValueKey('excess-refund-reference'),
                controller: _reference,
                enabled: _editable,
                maxLength: 30,
                keyboardType: TextInputType.number,
                inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                decoration: const InputDecoration(
                  labelText: 'Número de reembolso Flow',
                  counterText: '',
                ),
                validator: (text) =>
                    !RegExp(r'^[0-9]{1,30}$').hasMatch(text ?? '') ||
                        !RegExp(r'[1-9]').hasMatch(text ?? '')
                    ? 'Ingresa el número de reembolso.'
                    : null,
              ),
              const SizedBox(height: 12),
              OutlinedButton.icon(
                onPressed: _editable ? _pickDate : null,
                icon: const Icon(Icons.calendar_month_outlined),
                label: Text('Fecha efectiva: ${_day(_dateValue)}'),
              ),
            ],
            const SizedBox(height: 16),
            TextFormField(
              key: const ValueKey('excess-case-note'),
              controller: _reason,
              enabled: _editable,
              maxLength: 300,
              maxLines: 3,
              decoration: InputDecoration(
                labelText: widget.refund
                    ? 'Motivo de la devolución'
                    : 'Gestión realizada y próximo paso',
                helperText: 'No incluyas tarjetas, claves ni datos bancarios.',
              ),
              validator: (text) => text == null || text.trim().isEmpty
                  ? 'Describe la gestión realizada.'
                  : null,
            ),
            if (widget.refund)
              CheckboxListTile(
                value: _verified,
                onChanged: _editable
                    ? (value) => setState(() => _verified = value ?? false)
                    : null,
                title: const Text(
                  'Verifiqué en Flow la devolución completada y su correspondencia con esta orden.',
                ),
                contentPadding: EdgeInsets.zero,
              ),
            if (_error != null)
              Text(
                _error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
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
      FilledButton(
        onPressed: _busy ? null : _submit,
        child: Text(
          _draft == null ? 'Guardar registro' : 'Reintentar el mismo envío',
        ),
      ),
    ],
  );
}
