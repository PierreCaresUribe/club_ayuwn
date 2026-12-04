import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'charge_status_badge.dart';
import 'charge_cancellation.dart';
import 'charge_correction.dart';
import 'bank_transfer_dialog.dart';
import 'request_id.dart';
import 'tariffs_page.dart'
    show selectBillingMonth, billingMonthName, selectBillingTarget;

class _Failure implements Exception {
  const _Failure(this.status);
  final int status;
}

typedef _Call = Future<Map<String, dynamic>> Function(
  String,
  String, [
  Map<String, Object?>?,
]);
String _money(dynamic amount) =>
    '\$${'$amount'.replaceAllMapped(RegExp(r'\B(?=(\d{3})+(?!\d))'), (_) => '.')} CLP';
String _date(String value) => value.split('-').reversed.join('/');
String _message(Object error) {
  if (error is _Failure) {
    if ([403, 404].contains(error.status))
      return 'No tienes autorización para estos cobros.';
    if (error.status == 409)
      return 'El concepto ya existe, el período ya tiene un cobro de ingreso o cambió el mes de cobro. Actualiza antes de continuar.';
    if (error.status == 400)
      return 'Revisa el concepto, período, motivo y monto en pesos enteros.';
  }
  return 'No pudimos confirmar el resultado. Reintenta el mismo envío antes de crear otro cobro.';
}

bool _valid(dynamic row) =>
    row is Map<String, dynamic> &&
    row['id'] is String &&
    row['student_name'] is String &&
    row['concept'] is String &&
    row['period'] is String &&
    row['collection_month'] is String &&
    row['amount'] is int &&
    row['status_name'] is String &&
    row['due_date'] is String &&
    row['issued_at_display'] is String;

class ExtraordinaryChargesPage extends StatefulWidget {
  const ExtraordinaryChargesPage({
    super.key,
    required this.accessToken,
    this.clientFactory,
  });
  final String accessToken;
  final http.Client Function()? clientFactory;
  @override
  State<ExtraordinaryChargesPage> createState() =>
      _ExtraordinaryChargesPageState();
}

class _ExtraordinaryChargesPageState extends State<ExtraordinaryChargesPage> {
  late final http.Client _client;
  final _search = TextEditingController();
  List<Map<String, dynamic>> _rows = [];
  Map<String, dynamic>? _pending;
  String? _current, _following, _filter, _error;
  bool _busy = false,
      _loaded = false,
      _canCreate = false,
      _realDemoAvailable = false,
      _next = false,
      _expired = false;
  int _page = 1;
  @override
  void initState() {
    super.initState();
    _client = widget.clientFactory?.call() ?? http.Client();
    _load();
  }

  @override
  void dispose() {
    _client.close();
    _search.dispose();
    _pending = null;
    super.dispose();
  }

  Future<Map<String, dynamic>> _request(
    String method,
    String path, [
    Map<String, Object?>? data,
  ]) async {
    final request = http.Request(method, apiUri(path))
      ..followRedirects = false
      ..headers['Authorization'] = 'Bearer ${widget.accessToken}';
    if (data != null) {
      request.headers['Content-Type'] = 'application/json';
      request.body = jsonEncode(data);
    }
    final response = await _client
        .send(request)
        .then(http.Response.fromStream)
        .timeout(const Duration(seconds: 20));
    if (response.statusCode == 401 && mounted && !_expired) {
      _expired = true;
      _pending = null;
      final route = ModalRoute.of(context);
      Navigator.popUntil(context, (item) => item == route);
      Navigator.pop(context, true);
    }
    if ([403, 404].contains(response.statusCode) && mounted && !_expired)
      setState(() {
        _rows = [];
        _loaded = false;
        _canCreate = false;
        _pending = null;
        _error = _message(_Failure(response.statusCode));
      });
    if (![200, 201].contains(response.statusCode))
      throw _Failure(response.statusCode);
    final body = jsonDecode(utf8.decode(response.bodyBytes));
    if (body is! Map<String, dynamic>) throw const FormatException();
    return body;
  }

  Future<void> _load([int page = 1]) async {
    if (_busy || _expired) return;
    setState(() {
      _busy = true;
      _loaded = false;
      _rows = [];
      _canCreate = false;
      _error = null;
    });
    try {
      final body = await _request(
        'GET',
        Uri(
          path: '/api/cobros-extraordinarios/',
          queryParameters: {
            'page': '$page',
            'search': _search.text.trim(),
            if (_filter != null) 'month': _filter!,
          },
        ).toString(),
      );
      if (body['results'] is! List ||
          !(body['results'] as List).every(_valid) ||
          body['can_create'] is! bool ||
          body['current_month'] is! String ||
          body['next_collection_month'] is! String)
        throw const FormatException();
      if (mounted && !_expired)
        setState(() {
          _rows = List<Map<String, dynamic>>.from(body['results']);
          _canCreate = body['can_create'];
          _realDemoAvailable = body['real_demo_available'] == true;
          _current = body['current_month'];
          _following = body['next_collection_month'];
          _loaded = true;
          _next = body['next'] != null;
          _page = page;
        });
    } catch (error) {
      if (mounted && !_expired) setState(() => _error = _message(error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _transfer(Map<String, dynamic> row) async {
    if (_busy || _expired || !_canCreate || row['transfer_id'] is! String)
      return;
    final result = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => BankTransferDialog(
        charge: {...row, 'kind': 'extraordinary'},
        receiptId: row['transfer_id'] as String,
        call: (method, path, [body]) async {
          try {
            return await _request(method, path, body);
          } on _Failure catch (error) {
            throw TransferFailure(error.status);
          }
        },
      ),
    );
    if (mounted && !_expired && result != null) await _load(_page);
  }

  Future<void> _create() async {
    final target =
        _pending?['target'] as Map<String, dynamic>? ??
        await selectBillingTarget(
          context,
          call: _request,
          title: 'Elegir alumna',
          path: (page, search) => Uri(
            path: '/api/mensualidades/opciones/',
            queryParameters: {'page': '$page', 'search': search},
          ).toString(),
        );
    if (!mounted || _expired || target == null) return;
    final result = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _ExtraForm(
        call: _request,
        target: target,
        current: _current!,
        following: _following!,
        realDemoAvailable: _realDemoAvailable,
        pending: _pending,
        remember: (data) => _pending = data,
        clear: () => _pending = null,
      ),
    );
    if (!mounted || _expired) return;
    setState(() {});
    if (result == true) await _load();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Cobros extraordinarios')),
    body: ListView(
      padding: const EdgeInsets.all(20),
      children: [
        const Text(
          'Cada concepto conserva su monto y período por separado. Administración decide el importe autorizado y puede consultar una sugerencia opcional para ingresos parciales.',
        ),
        const SizedBox(height: 16),
        OutlinedButton.icon(
          onPressed: _busy || _current == null
              ? null
              : () async {
                  final month = await selectBillingMonth(
                    context,
                    _filter ?? _current!,
                  );
                  if (!mounted || month == null) return;
                  setState(() => _filter = month);
                  _load();
                },
          icon: const Icon(Icons.calendar_month),
          label: Text(
            _filter == null
                ? 'Filtrar por mes de cobro'
                : 'Cobro: ${billingMonthName(_filter!)}',
          ),
        ),
        if (_filter != null)
          TextButton(
            onPressed: _busy
                ? null
                : () {
                    setState(() => _filter = null);
                    _load();
                  },
            child: const Text('Mostrar todos los meses'),
          ),
        TextField(
          controller: _search,
          enabled: !_busy,
          decoration: InputDecoration(
            labelText: 'Buscar alumna',
            suffixIcon: IconButton(
              onPressed: _busy ? null : () => _load(),
              icon: const Icon(Icons.search),
            ),
          ),
          onSubmitted: (_) => _load(),
        ),
        const SizedBox(height: 16),
        if (_loaded && _canCreate)
          FilledButton.icon(
            onPressed: _busy ? null : _create,
            icon: const Icon(Icons.add),
            label: Text(
              _pending == null
                  ? 'Registrar cobro extraordinario'
                  : 'Reintentar registro pendiente',
            ),
          ),
        Align(
          alignment: Alignment.centerRight,
          child: TextButton.icon(
            onPressed: _busy ? null : () => _load(),
            icon: const Icon(Icons.refresh),
            label: const Text('Actualizar'),
          ),
        ),
        if (_busy) const LinearProgressIndicator(),
        if (_error != null)
          Text(
            _error!,
            style: TextStyle(color: Theme.of(context).colorScheme.error),
          ),
        if (_loaded && _rows.isEmpty)
          const Text('No hay cobros extraordinarios en esta consulta.'),
        for (final row in _rows)
          Card.outlined(
            margin: const EdgeInsets.only(top: 12, bottom: 4),
            child: Padding(
              padding: const EdgeInsets.all(18),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    row['student_name'],
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                  const SizedBox(height: 8),
                  Text(row['concept']),
                  Text('Período: ${billingMonthName(row['period'])}'),
                  const SizedBox(height: 12),
                  Text(
                    _money(row['amount']),
                    style: Theme.of(context).textTheme.titleLarge,
                  ),
                  const SizedBox(height: 8),
                  ChargeStatusBadge(
                    status: row['status'],
                    label: row['status_name'],
                  ),
                  const SizedBox(height: 12),
                  Text(
                    row['timing'] == 'immediate'
                        ? 'Cobro inmediato'
                        : 'Mes de cobro: ${billingMonthName(row['collection_month'])}',
                  ),
                  Text('Vence: ${_date(row['due_date'])}'),
                  if (row['reason'] is String) ...[
                    const SizedBox(height: 8),
                    Text('Motivo: ${row['reason']}'),
                  ],
                  const SizedBox(height: 10),
                  Text(
                    'Registrado: ${row['issued_at_display']} · Administración',
                  ),
                  if (_canCreate)
                    ChargeCancellationControl(
                      key: ValueKey('charge-actions-${row['id']}'),
                      charge: row,
                      enabled: !_busy,
                      onChanged: () => _load(_page),
                      call: (method, path, [body]) async {
                        try {
                          return await _request(method, path, body);
                        } on _Failure catch (error) {
                          throw CancellationFailure(error.status);
                        }
                      },
                    ),
                  ChargeCorrectionNote(charge: row),
                  if (row['status'] == 'cancelled')
                    const Padding(
                      padding: EdgeInsets.only(top: 8),
                      child: Text('Este cobro no requiere pago.'),
                    ),
                  if (_canCreate && row['transfer_id'] is String)
                    Padding(
                      padding: const EdgeInsets.only(top: 12),
                      child: OutlinedButton.icon(
                        onPressed: _busy ? null : () => _transfer(row),
                        icon: const Icon(Icons.receipt_long),
                        label: const Text('Ver transferencia histórica'),
                      ),
                    ),
                ],
              ),
            ),
          ),
        if (_loaded)
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              TextButton(
                onPressed: _busy || _page == 1 ? null : () => _load(_page - 1),
                child: const Text('Anterior'),
              ),
              Text('Página $_page'),
              TextButton(
                onPressed: _busy || !_next ? null : () => _load(_page + 1),
                child: const Text('Siguiente'),
              ),
            ],
          ),
      ],
    ),
  );
}

class _ExtraForm extends StatefulWidget {
  const _ExtraForm({
    required this.call,
    required this.target,
    required this.current,
    required this.following,
    this.realDemoAvailable = false,
    required this.remember,
    required this.clear,
    this.pending,
  });
  final _Call call;
  final Map<String, dynamic> target;
  final String current, following;
  final bool realDemoAvailable;
  final Map<String, dynamic>? pending;
  final ValueChanged<Map<String, dynamic>> remember;
  final VoidCallback clear;
  @override
  State<_ExtraForm> createState() => _ExtraFormState();
}

class _ExtraFormState extends State<_ExtraForm> {
  final _form = GlobalKey<FormState>();
  late final TextEditingController _concept, _amount, _reason, _day;
  late String _period;
  String _purpose = 'entry', _timing = 'immediate';
  Map<String, Object?>? _body;
  Map<String, dynamic>? _suggestion;
  String? _suggestionError;
  bool _loadingSuggestion = false;
  int _suggestionEpoch = 0;
  String? _error;
  bool _busy = false, _blocked = false;
  @override
  void initState() {
    super.initState();
    final data = widget.pending?['body'] as Map?;
    _body = data == null ? null : Map<String, Object?>.from(data);
    _period = data?['period'] ?? widget.current;
    _purpose = data?['purpose'] ?? 'entry';
    _timing = data?['timing'] ?? 'immediate';
    _concept = TextEditingController(text: data?['concept'] ?? '');
    _amount = TextEditingController(text: data?['amount']?.toString() ?? '');
    _reason = TextEditingController(text: data?['reason'] ?? '');
    _day = TextEditingController(text: '${data?['due_day'] ?? 5}');
  }

  @override
  void dispose() {
    _suggestionEpoch++;
    _concept.dispose();
    _amount.dispose();
    _reason.dispose();
    _day.dispose();
    super.dispose();
  }

  void _clearSuggestion() {
    _suggestionEpoch++;
    _suggestion = null;
    _suggestionError = null;
    _loadingSuggestion = false;
  }

  Future<void> _loadSuggestion() async {
    if (_busy ||
        _blocked ||
        _body != null ||
        _purpose != 'entry' ||
        _loadingSuggestion)
      return;
    final epoch = ++_suggestionEpoch;
    final period = _period;
    setState(() {
      _loadingSuggestion = true;
      _suggestion = null;
      _suggestionError = null;
    });
    try {
      final data = await widget.call(
        'GET',
        '/api/alumnas/${widget.target['id']}/cobros-extraordinarios/sugerencia/?period=$period',
      );
      if (data['is_binding'] != false ||
          data['message'] is! String ||
          (data['amount'] != null &&
              (data['amount'] is! int ||
                  data['base_amount'] is! int ||
                  data['covered_days'] is! int ||
                  data['days_in_month'] is! int)))
        throw const FormatException();
      if (mounted &&
          epoch == _suggestionEpoch &&
          _period == period &&
          _body == null)
        setState(() => _suggestion = data);
    } catch (error) {
      if (mounted && epoch == _suggestionEpoch && _body == null)
        setState(() {
          _suggestionError =
              error is _Failure && [403, 404].contains(error.status)
              ? _message(error)
              : 'No pudimos consultar la sugerencia. Puedes continuar con el monto autorizado.';
          if (error is _Failure && [403, 404].contains(error.status))
            _blocked = true;
        });
    } finally {
      if (mounted && epoch == _suggestionEpoch)
        setState(() => _loadingSuggestion = false);
    }
  }

  Future<void> _save() async {
    if (_busy || _blocked || !_form.currentState!.validate()) return;
    if (_body == null) {
      final body = <String, Object?>{
        'request_id': newRequestId(),
        'student_id': widget.target['id'],
        'purpose': _purpose,
        'concept': _concept.text.trim(),
        'period': _period,
        'amount': int.parse(_amount.text),
        'reason': _reason.text.trim(),
        'timing': _timing,
        'due_day': _timing == 'immediate' ? 5 : int.parse(_day.text),
        'expected_collection_month': _timing == 'immediate'
            ? widget.current
            : widget.following,
      };
      final accepted = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: const Text('Confirmar cobro extraordinario'),
          content: Text(
            '${widget.target['name']}\n${body['concept']}\n${billingMonthName(_period)}\n${_money(body['amount'])}\n${_timing == 'immediate' ? 'Exigible inmediatamente' : 'Cobro en ${billingMonthName(widget.following)}'}\n\nSe conservará como concepto independiente.${_purpose == 'demo' ? '\n\nSe habilitará para pagar con dinero real. Registrar el cobro no realiza el pago.' : ''}',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('Cancelar'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: const Text('Confirmar registro'),
            ),
          ],
        ),
      );
      if (!mounted || accepted != true) return;
      _body = Map<String, Object?>.unmodifiable(body);
      widget.remember({'target': widget.target, 'body': _body});
    }
    setState(() {
      _busy = true;
      _error = null;
      _clearSuggestion();
    });
    try {
      final data = await widget.call(
        'POST',
        '/api/cobros-extraordinarios/',
        _body,
      );
      if (!_valid(data['charge'])) throw const FormatException();
      widget.clear();
      if (mounted) Navigator.pop(context, true);
    } catch (error) {
      if (mounted)
        setState(() {
          _error = _message(error);
          if (error is _Failure &&
              [400, 403, 404, 409].contains(error.status)) {
            _blocked = true;
            widget.clear();
          }
        });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final enabled = !_busy && _body == null && !_blocked;
    return PopScope(
      canPop: !_busy,
      child: AlertDialog(
        title: const Text('Nuevo cobro extraordinario'),
        content: SizedBox(
          width: 460,
          child: SingleChildScrollView(
            child: Form(
              key: _form,
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(widget.target['name']),
                  const SizedBox(height: 16),
                  DropdownButtonFormField<String>(
                    initialValue: _purpose,
                    isExpanded: true,
                    decoration: const InputDecoration(
                      labelText: 'Tipo de concepto',
                    ),
                    items: [
                      DropdownMenuItem(
                        value: 'entry',
                        child: Text('Ingreso a mitad de mes'),
                      ),
                      DropdownMenuItem(
                        value: 'other',
                        child: Text('Otro concepto autorizado'),
                      ),
                      if (widget.realDemoAvailable || _purpose == 'demo')
                        const DropdownMenuItem(
                          value: 'demo',
                          child: Text('Verificación de pago'),
                        ),
                    ],
                    onChanged: enabled
                        ? (value) => setState(() {
                            _purpose = value!;
                            if (_purpose == 'demo') {
                              final now = DateTime.now();
                              String two(int value) =>
                                  value.toString().padLeft(2, '0');
                              _concept.text =
                                  'Verificación de pago · ${two(now.day)}/${two(now.month)}/${now.year} ${two(now.hour)}:${two(now.minute)}:${two(now.second)}';
                              _amount.text = '351';
                              _timing = 'immediate';
                              _period = widget.current;
                              if (_reason.text.trim().isEmpty) {
                                _reason.text =
                                    'Verificación autorizada de pago.';
                              }
                            } else if (_amount.text == '351') {
                              _amount.clear();
                            }
                            _clearSuggestion();
                          })
                        : null,
                  ),
                  const SizedBox(height: 16),
                  TextFormField(
                    controller: _concept,
                    enabled: enabled,
                    maxLength: 120,
                    decoration: const InputDecoration(labelText: 'Concepto'),
                    validator: (value) => value == null || value.trim().isEmpty
                        ? 'Indica el concepto.'
                        : null,
                  ),
                  const SizedBox(height: 8),
                  if (_purpose == 'demo')
                    const Padding(
                      padding: EdgeInsets.only(bottom: 12),
                      child: Text(
                        'Este cobro utiliza dinero real. Revisa el importe; el apoderado deberá confirmar y pagar en Flow.',
                      ),
                    ),
                  const Text('Período al que corresponde'),
                  OutlinedButton.icon(
                    onPressed: enabled
                        ? () async {
                            final month = await selectBillingMonth(
                              context,
                              _period,
                            );
                            if (mounted && month != null)
                              setState(() {
                                _period = month;
                                _clearSuggestion();
                              });
                          }
                        : null,
                    icon: const Icon(Icons.calendar_month),
                    label: Text(billingMonthName(_period)),
                  ),
                  const SizedBox(height: 16),
                  if (_purpose == 'entry') ...[
                    TextButton.icon(
                      onPressed: enabled && !_loadingSuggestion
                          ? _loadSuggestion
                          : null,
                      icon: const Icon(Icons.calculate_outlined),
                      label: const Text('Ver monto orientativo'),
                    ),
                    if (_loadingSuggestion) const LinearProgressIndicator(),
                    if (_suggestionError != null) Text(_suggestionError!),
                    if (_suggestion != null) ...[
                      if (_suggestion!['amount'] != null) ...[
                        Text(
                          'Monto orientativo: ${_money(_suggestion!['amount'])}',
                        ),
                        Text(
                          '${_money(_suggestion!['base_amount'])} × ${_suggestion!['covered_days']}/${_suggestion!['days_in_month']} días',
                        ),
                      ],
                      Text(_suggestion!['message']),
                      if (_suggestion!['basis_label'] is String)
                        Text(_suggestion!['basis_label']),
                      if (_suggestion!['amount'] is int &&
                          _suggestion!['amount'] > 0)
                        OutlinedButton(
                          onPressed: enabled
                              ? () => setState(
                                  () => _amount.text =
                                      '${_suggestion!['amount']}',
                                )
                              : null,
                          child: const Text('Usar monto sugerido'),
                        ),
                    ],
                    const SizedBox(height: 12),
                  ],
                  TextFormField(
                    controller: _amount,
                    enabled: enabled,
                    readOnly: _purpose == 'demo',
                    keyboardType: TextInputType.number,
                    inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                    decoration: const InputDecoration(
                      labelText: 'Monto autorizado en CLP',
                      prefixText: r'$ ',
                    ),
                    validator: (value) {
                      final amount = int.tryParse(value ?? '');
                      return amount == null || amount < 1 || amount > 2147483647
                          ? 'Ingresa un monto entero mayor que cero.'
                          : null;
                    },
                  ),
                  const SizedBox(height: 16),
                  DropdownButtonFormField<String>(
                    initialValue: _timing,
                    isExpanded: true,
                    decoration: const InputDecoration(
                      labelText: 'Cuándo cobrar',
                    ),
                    items: [
                      const DropdownMenuItem(
                        value: 'immediate',
                        child: Text('Inmediatamente'),
                      ),
                      DropdownMenuItem(
                        value: 'next_month',
                        child: Text(
                          'Mes siguiente: ${billingMonthName(widget.following)}',
                        ),
                      ),
                    ],
                    onChanged: enabled && _purpose != 'demo'
                        ? (value) => setState(() => _timing = value!)
                        : null,
                  ),
                  if (_timing == 'next_month') ...[
                    const SizedBox(height: 16),
                    TextFormField(
                      controller: _day,
                      enabled: enabled,
                      keyboardType: TextInputType.number,
                      inputFormatters: [
                        FilteringTextInputFormatter.digitsOnly,
                        LengthLimitingTextInputFormatter(2),
                      ],
                      decoration: const InputDecoration(
                        labelText: 'Día de vencimiento del mes siguiente',
                      ),
                      validator: (value) {
                        final day = int.tryParse(value ?? '');
                        return day == null || day < 1 || day > 31
                            ? 'Elige un día entre 1 y 31.'
                            : null;
                      },
                    ),
                  ],
                  const SizedBox(height: 16),
                  TextFormField(
                    controller: _reason,
                    enabled: enabled,
                    maxLength: 300,
                    maxLines: 2,
                    decoration: const InputDecoration(
                      labelText: 'Motivo y autorización',
                    ),
                    validator: (value) => value == null || value.trim().isEmpty
                        ? 'Registra el motivo y la autorización.'
                        : null,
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
            onPressed: _busy ? null : () => Navigator.pop(context, _blocked),
            child: Text(_blocked ? 'Cerrar y actualizar' : 'Cerrar'),
          ),
          FilledButton(
            onPressed: _busy || _blocked ? null : _save,
            child: Text(
              _busy
                  ? 'Guardando…'
                  : _body == null
                  ? 'Registrar cobro'
                  : 'Reintentar el mismo envío',
            ),
          ),
        ],
      ),
    );
  }
}
