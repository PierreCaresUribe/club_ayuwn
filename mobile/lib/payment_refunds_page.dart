import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'request_id.dart';

String refundMoney(int amount) =>
    '\$${'$amount'.replaceAllMapped(RegExp(r'\B(?=(\d{3})+(?!\d))'), (_) => '.')} CLP';

bool validRefundSummary(dynamic value, int amount) =>
    value is Map &&
    value['refunded_amount'] is int &&
    value['refunded_amount'] >= 0 &&
    value['refunded_amount'] <= amount &&
    value['retained_amount'] == amount - value['refunded_amount'] &&
    value['refund_count'] is int &&
    value['refund_count'] >= 0 &&
    value['status_name'] is String;

class RefundSummaryNote extends StatelessWidget {
  const RefundSummaryNote({super.key, required this.payment});
  final Map<String, dynamic> payment;
  @override
  Widget build(BuildContext context) {
    final summary = payment['refund_summary'];
    if (!validRefundSummary(summary, payment['amount']) ||
        summary['refunded_amount'] == 0) {
      return const SizedBox.shrink();
    }
    return Padding(
      padding: const EdgeInsets.only(top: 12),
      child: Card.filled(
        color: Theme.of(context).colorScheme.secondaryContainer,
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Icon(Icons.assignment_return),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      summary['status_name'],
                      style: const TextStyle(fontWeight: FontWeight.bold),
                    ),
                    Text(
                      'Devuelto: ${refundMoney(summary['refunded_amount'])}',
                    ),
                    Text(
                      'Importe restante del pago: ${refundMoney(summary['retained_amount'])}',
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _Failure implements Exception {
  const _Failure(this.status);
  final int status;
}

class PaymentRefundsPage extends StatefulWidget {
  const PaymentRefundsPage({
    super.key,
    required this.accessToken,
    required this.payment,
    this.clientFactory,
  });
  final String accessToken;
  final Map<String, dynamic> payment;
  final http.Client Function()? clientFactory;
  @override
  State<PaymentRefundsPage> createState() => _PaymentRefundsPageState();
}

class _PaymentRefundsPageState extends State<PaymentRefundsPage> {
  late final http.Client _client;
  Map<String, dynamic>? _payment;
  List<Map<String, dynamic>> _rows = [];
  Map<String, Object?>? _draft;
  String? _error, _serverDate;
  bool _busy = false, _expired = false, _next = false;
  int _page = 1;
  String get _path => '/api/pagos/flow/${widget.payment['id']}/devoluciones/';
  bool get _active =>
      mounted && !_expired && (ModalRoute.of(context)?.isCurrent ?? false);
  @override
  void initState() {
    super.initState();
    _client = widget.clientFactory?.call() ?? http.Client();
    _load();
  }

  @override
  void dispose() {
    _client.close();
    _rows = [];
    _payment = null;
    _draft = null;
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
    if (![200, 201].contains(response.statusCode)) {
      throw _Failure(response.statusCode);
    }
    final data = jsonDecode(utf8.decode(response.bodyBytes));
    if (data is! Map<String, dynamic>) throw const FormatException();
    return data;
  }

  Future<void> _load([int page = 1]) async {
    if (_busy || _expired) return;
    setState(() {
      _busy = true;
      _payment = null;
      _rows = [];
      _error = null;
    });
    try {
      final data = await _call('GET', '$_path?page=$page');
      if (!mounted || !_active) return;
      final payment = data['payment'];
      if (payment is! Map<String, dynamic> ||
          payment['id'] != widget.payment['id'] ||
          payment['source'] != 'flow' ||
          payment['amount'] != widget.payment['amount'] ||
          payment['charge_id'] != widget.payment['charge_id'] ||
          payment['is_test'] != widget.payment['is_test'] ||
          payment['student_name'] is! String ||
          payment['can_register_refund'] is! bool ||
          !validRefundSummary(payment['refund_summary'], payment['amount']) ||
          data['server_date'] is! String ||
          DateTime.tryParse(data['server_date']) == null ||
          data['count'] is! int ||
          data['count'] < 0 ||
          data['results'] is! List ||
          !(data['results'] as List).every(
            (row) =>
                row is Map<String, dynamic> &&
                row['id'] is String &&
                row['amount'] is int &&
                row['amount'] > 0 &&
                row['currency'] == 'CLP' &&
                row['refunded_on'] is String &&
                row['recorded_at_display'] is String &&
                row['recorded_by_name'] == 'Administración' &&
                row['verification'] == 'administrative' &&
                row['is_test'] == payment['is_test'],
          )) {
        throw const FormatException();
      }
      setState(() {
        _payment = payment;
        _rows = List<Map<String, dynamic>>.from(data['results']);
        _serverDate = data['server_date'];
        _next = data['next'] != null;
        _page = page;
      });
    } catch (error) {
      if (!mounted || !_active) return;
      if (error is _Failure && error.status == 401) {
        _expired = true;
        _draft = null;
        Navigator.pop(context, true);
        return;
      }
      setState(
        () => _error = error is _Failure && [403, 404].contains(error.status)
            ? 'No tienes autorización para consultar estas devoluciones.'
            : 'No pudimos consultar las devoluciones. Vuelve a intentarlo.',
      );
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _register() async {
    final result = await showDialog<String>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _RefundDialog(
        payment: _payment!,
        serverDate: _serverDate!,
        draft: _draft,
        call: (body) => _call('POST', _path, body),
        remember: (body) {
          if (mounted) _draft = body;
        },
      ),
    );
    if (!mounted) return;
    if (result == 'expired') {
      _expired = true;
      _draft = null;
      Navigator.pop(context, true);
      return;
    }
    await _load(_page);
  }

  @override
  Widget build(BuildContext context) {
    final payment = _payment;
    return Scaffold(
      appBar: AppBar(title: const Text('Devoluciones del pago')),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          const Text(
            'Aquí se registran devoluciones completadas en Flow y verificadas por Administración. Esta pantalla no devuelve dinero.',
          ),
          const SizedBox(height: 16),
          if (_busy) const LinearProgressIndicator(),
          if (_error != null)
            Text(
              _error!,
              style: TextStyle(color: Theme.of(context).colorScheme.error),
            ),
          if (payment != null) ...[
            Text(
              payment['student_name'],
              style: Theme.of(context).textTheme.titleLarge,
            ),
            const SizedBox(height: 12),
            Text('Pago original: ${refundMoney(payment['amount'])}'),
            if (payment['is_test'] == true)
              const Text('Flow Sandbox · registro de prueba'),
            if (payment['flow_order_number'] != null)
              Text('Orden de pago Flow: ${payment['flow_order_number']}'),
            RefundSummaryNote(payment: payment),
            const SizedBox(height: 12),
            const Text(
              'El pago original se conserva. Registrar una devolución no vuelve a generar la deuda.',
            ),
            const SizedBox(height: 16),
            if (payment['can_register_refund'] == true || _draft != null)
              FilledButton.icon(
                onPressed: _busy ? null : _register,
                icon: const Icon(Icons.assignment_return),
                label: Text(
                  _draft == null
                      ? 'Registrar devolución completada'
                      : 'Reintentar el mismo registro',
                ),
              ),
            if (_rows.isEmpty)
              const Padding(
                padding: EdgeInsets.only(top: 16),
                child: Text('No hay devoluciones registradas.'),
              ),
            for (final row in _rows)
              Card.outlined(
                margin: const EdgeInsets.only(top: 16),
                child: Padding(
                  padding: const EdgeInsets.all(18),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        refundMoney(row['amount']),
                        style: Theme.of(context).textTheme.titleLarge,
                      ),
                      const SizedBox(height: 10),
                      Text(
                        'Fecha de devolución: ${(row['refunded_on'] as String).split('-').reversed.join('/')}',
                      ),
                      Text(
                        'Registrado: ${row['recorded_at_display']} · Administración',
                      ),
                      if (row['reference'] is String)
                        Text('Número de reembolso Flow: ${row['reference']}'),
                      if (row['reason'] is String)
                        Text('Motivo: ${row['reason']}'),
                      const SizedBox(height: 8),
                      const Text(
                        'Verificación realizada por Administración en Flow.',
                      ),
                    ],
                  ),
                ),
              ),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                TextButton(
                  onPressed: _page > 1 && !_busy
                      ? () => _load(_page - 1)
                      : null,
                  child: const Text('Anterior'),
                ),
                Text('Página $_page'),
                TextButton(
                  onPressed: _next && !_busy ? () => _load(_page + 1) : null,
                  child: const Text('Siguiente'),
                ),
              ],
            ),
          ],
          OutlinedButton.icon(
            onPressed: _busy ? null : () => _load(_page),
            icon: const Icon(Icons.refresh),
            label: const Text('Actualizar devoluciones'),
          ),
        ],
      ),
    );
  }
}

class _RefundDialog extends StatefulWidget {
  const _RefundDialog({
    required this.payment,
    required this.serverDate,
    required this.call,
    required this.remember,
    this.draft,
  });
  final Map<String, dynamic> payment;
  final String serverDate;
  final Map<String, Object?>? draft;
  final Future<Map<String, dynamic>> Function(Map<String, Object?>) call;
  final ValueChanged<Map<String, Object?>?> remember;
  @override
  State<_RefundDialog> createState() => _RefundDialogState();
}

class _RefundDialogState extends State<_RefundDialog> {
  final _form = GlobalKey<FormState>();
  final _amount = TextEditingController(),
      _reference = TextEditingController(),
      _reason = TextEditingController();
  Map<String, Object?>? _body;
  late String _date;
  bool _verified = false, _busy = false, _blocked = false;
  String? _error;
  bool get _active => mounted && (ModalRoute.of(context)?.isCurrent ?? false);
  int get _available => widget.payment['refund_summary']['retained_amount'];
  @override
  void initState() {
    super.initState();
    _body = widget.draft == null
        ? null
        : Map<String, Object?>.from(widget.draft!);
    _amount.text = '${_body?['amount'] ?? _available}';
    _reference.text = _body?['reference'] as String? ?? '';
    _reason.text = _body?['reason'] as String? ?? '';
    _date = _body?['refunded_on'] as String? ?? widget.serverDate;
    _verified = _body != null;
  }

  @override
  void dispose() {
    _amount.dispose();
    _reference.dispose();
    _reason.dispose();
    _body = null;
    super.dispose();
  }

  Future<void> _submit() async {
    if (_busy || _blocked || !_form.currentState!.validate()) return;
    if (!_verified) {
      setState(
        () => _error = 'Comprueba primero en Flow que el reembolso está completado y corresponde a este pago.',
      );
      return;
    }
    _body ??= {
      'request_id': newRequestId(),
      'amount': int.parse(_amount.text),
      'expected_refunded_amount':
          widget.payment['refund_summary']['refunded_amount'],
      'reference': _reference.text.trim(),
      'refunded_on': _date,
      'reason': _reason.text.trim(),
      'verified_completed': true,
    };
    widget.remember(Map<String, Object?>.from(_body!));
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final data = await widget.call(_body!);
      final row = data['refund'];
      if (data['order_id'] != widget.payment['id'] ||
          row is! Map ||
          row['id'] is! String ||
          !RegExp(r'^[0-9a-fA-F-]{36}$').hasMatch(row['id']) ||
          row['amount'] != _body!['amount'] ||
          row['reference'] != _body!['reference'] ||
          row['refunded_on'] != _body!['refunded_on'] ||
          row['reason'] != _body!['reason'] ||
          row['currency'] != 'CLP' ||
          row['recorded_by_name'] != 'Administración' ||
          row['verification'] != 'administrative' ||
          row['recorded_at_display'] is! String ||
          row['is_test'] != widget.payment['is_test']) {
        throw const FormatException();
      }
      if (!mounted || !_active) return;
      widget.remember(null);
      Navigator.pop(context, 'saved');
    } catch (error) {
      if (!mounted || !_active) return;
      if (error is _Failure && error.status == 401) {
        widget.remember(null);
        Navigator.pop(context, 'expired');
        return;
      }
      setState(() {
        if (error is _Failure && [400, 403, 404, 409].contains(error.status)) {
          _body = null;
          widget.remember(null);
          _blocked = error.status != 400;
          _error = error.status == 400
              ? 'Revisa importe, número de reembolso y fecha entre el pago y hoy.'
              : error.status == 409
              ? 'El registro cambió o el reembolso ya existe. Cierra y actualiza antes de continuar.'
              : 'No tienes autorización para registrar esta devolución.';
        } else {
          _error = 'No pudimos confirmar el registro. Reintenta la misma solicitud para evitar duplicados.';
        }
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: !_busy,
    child: AlertDialog(
      title: const Text('Registrar devolución completada'),
      content: SizedBox(
        width: 480,
        child: SingleChildScrollView(
          child: Form(
            key: _form,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text('Disponible para registrar: ${refundMoney(_available)}'),
                if (widget.payment['flow_order_number'] != null)
                  Text(
                    'Orden de pago Flow: ${widget.payment['flow_order_number']}',
                  ),
                const SizedBox(height: 16),
                const Text(
                  'Comprueba en Flow el número, importe, fecha, pago original y estado completado del reembolso. Una solicitud pendiente no es una devolución completada.',
                ),
                const SizedBox(height: 18),
                TextFormField(
                  controller: _amount,
                  enabled: !_busy && !_blocked,
                  readOnly: _body != null,
                  decoration: const InputDecoration(
                    labelText: 'Monto devuelto en CLP',
                  ),
                  keyboardType: TextInputType.number,
                  inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                  validator: (value) {
                    final amount = int.tryParse(value ?? '');
                    return amount == null ||
                            amount < 1 ||
                            amount >
                                (_body == null
                                    ? _available
                                    : widget.payment['amount'])
                        ? 'Ingresa un importe entre 1 y el saldo disponible.'
                        : null;
                  },
                ),
                const SizedBox(height: 16),
                TextFormField(
                  controller: _reference,
                  enabled: !_busy && !_blocked,
                  readOnly: _body != null,
                  decoration: const InputDecoration(
                    labelText: 'Número de reembolso Flow',
                  ),
                  maxLength: 30,
                  keyboardType: TextInputType.number,
                  inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                  validator: (value) =>
                      RegExp(r'^[0-9]{1,30}$').hasMatch(value ?? '') &&
                          BigInt.parse(value!) > BigInt.zero
                      ? null
                      : 'Ingresa el número de reembolso de Flow.',
                ),
                OutlinedButton.icon(
                  onPressed: _busy || _blocked || _body != null
                      ? null
                      : () async {
                          final today = DateTime.parse(widget.serverDate);
                          final date = await showDatePicker(
                            context: context,
                            initialDate: DateTime.parse(_date),
                            firstDate: DateTime(2000),
                            lastDate: today,
                          );
                          if (mounted && date != null) {
                            setState(
                              () => _date =
                                  '${date.year.toString().padLeft(4, '0')}-${date.month.toString().padLeft(2, '0')}-${date.day.toString().padLeft(2, '0')}',
                            );
                          }
                        },
                  icon: const Icon(Icons.calendar_month),
                  label: Text(
                    'Fecha de devolución: ${_date.split('-').reversed.join('/')}',
                  ),
                ),
                const SizedBox(height: 16),
                TextFormField(
                  controller: _reason,
                  enabled: !_busy && !_blocked,
                  readOnly: _body != null,
                  decoration: const InputDecoration(
                    labelText: 'Motivo de la devolución',
                  ),
                  maxLength: 300,
                  maxLines: 3,
                  validator: (value) => value == null || value.trim().isEmpty
                      ? 'Indica el motivo.'
                      : null,
                ),
                CheckboxListTile(
                  contentPadding: EdgeInsets.zero,
                  value: _verified,
                  onChanged: _busy || _blocked || _body != null
                      ? null
                      : (value) => setState(() => _verified = value ?? false),
                  title: const Text(
                    'Verifiqué en Flow que este reembolso está completado y corresponde al pago original.',
                  ),
                ),
                if (_error != null)
                  Text(
                    _error!,
                    style: TextStyle(
                      color: Theme.of(context).colorScheme.error,
                    ),
                  ),
              ],
            ),
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: _busy ? null : () => Navigator.pop(context, 'closed'),
          child: Text(
            _body != null
                ? 'Cerrar y conservar solicitud'
                : _blocked
                ? 'Cerrar y actualizar'
                : 'Cancelar',
          ),
        ),
        FilledButton(
          onPressed: _busy || _blocked ? null : _submit,
          child: Text(
            _busy
                ? 'Registrando…'
                : _body != null
                ? 'Reintentar el mismo registro'
                : 'Registrar devolución',
          ),
        ),
      ],
    ),
  );
}
