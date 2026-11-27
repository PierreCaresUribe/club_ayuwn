import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'charge_status_badge.dart';
import 'flow_excess_page.dart';

class _Failure implements Exception {
  const _Failure(this.status);
  final int status;
}

typedef _Call = Future<Map<String, dynamic>> Function(
  String,
  String, [
  Map<String, Object?>?,
]);
const _states = {
  'creating',
  'unknown',
  'pending',
  'review',
  'paid',
  'excess',
  'rejected',
  'cancelled',
};
bool _valid(dynamic row) =>
    row is Map<String, dynamic> &&
    row['id'] is String &&
    RegExp(
      r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$',
    ).hasMatch(row['id']) &&
    row['amount'] is int &&
    row['amount'] > 0 &&
    row['currency'] == 'CLP' &&
    ((row['environment'] == 'sandbox' && row['is_test'] == true) ||
        (row['environment'] == 'production' &&
            row['is_test'] == false &&
            row['amount'] >= 351 &&
            row['amount'] <= 1000 &&
            row['merchant_name'] is String &&
            row['merchant_name'].isNotEmpty)) &&
    _states.contains(row['state']) &&
    row['state_name'] is String &&
    row['checkout_url'] == null &&
    row['student_name'] is String &&
    row['concept'] is String &&
    row['requested_by_name'] is String &&
    row['created_at_display'] is String &&
    row['expires_at_display'] is String;
String _money(dynamic value) =>
    '\$${'$value'.replaceAllMapped(RegExp(r'\B(?=(\d{3})+(?!\d))'), (_) => '.')} CLP';
String? _colorState(String state, [bool resolved = false]) =>
    state == 'paid' || (state == 'excess' && resolved)
    ? 'paid'
    : state == 'excess'
    ? 'overdue'
    : {'creating', 'unknown', 'pending', 'review'}.contains(state)
    ? 'pending'
    : null;
String _message(Object error) =>
    error is _Failure && {403, 404}.contains(error.status)
    ? 'No tienes autorización para revisar este intento.'
    : 'No pudimos confirmar la consulta. Vuelve a intentarlo.';

class FlowReviewPage extends StatefulWidget {
  const FlowReviewPage({
    super.key,
    required this.accessToken,
    this.clientFactory,
  });
  final String accessToken;
  final http.Client Function()? clientFactory;
  @override
  State<FlowReviewPage> createState() => _FlowReviewPageState();
}

class _FlowReviewPageState extends State<FlowReviewPage> {
  late final http.Client _client;
  final _search = TextEditingController();
  List<Map<String, dynamic>> _rows = [];
  String _state = 'attention';
  String? _error;
  bool _busy = false, _loaded = false, _expired = false, _next = false;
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
    _rows = [];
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
    if (response.statusCode == 401 && mounted && !_expired) {
      _expired = true;
      _rows = [];
      final route = ModalRoute.of(context);
      Navigator.of(context).popUntil((item) => item == route);
      Navigator.pop(context, true);
    }
    if ({403, 404}.contains(response.statusCode) && mounted && !_expired) {
      setState(() {
        _rows = [];
        _loaded = false;
      });
    }
    if (!{200, 202}.contains(response.statusCode))
      throw _Failure(response.statusCode);
    final data = jsonDecode(utf8.decode(response.bodyBytes));
    if (data is! Map<String, dynamic>) throw const FormatException();
    return data;
  }

  Future<void> _load([int page = 1]) async {
    if (_busy || _expired) return;
    setState(() {
      _busy = true;
      _loaded = false;
      _rows = [];
      _error = null;
    });
    try {
      final path = Uri(
        path: '/api/pagos/flow/ordenes/',
        queryParameters: {
          'state': _state,
          'search': _search.text.trim(),
          'page': '$page',
        },
      ).toString();
      final data = await _call('GET', path);
      if (!mounted || _expired) return;
      if (data['results'] is! List || !(data['results'] as List).every(_valid))
        throw const FormatException();
      setState(() {
        _rows = List<Map<String, dynamic>>.from(data['results']);
        _next = data['next'] != null;
        _page = page;
        _loaded = true;
      });
    } catch (error) {
      if (mounted && !_expired) setState(() => _error = _message(error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _open(Map<String, dynamic> row) async {
    // The dialog displays only freshly authorized detail, including its backdrop.
    setState(() {
      _rows = [];
      _loaded = false;
    });
    final destination = await showDialog<String>(
      context: context,
      builder: (_) => _ReviewDialog(selected: row, call: _call),
    );
    if (mounted && !_expired && destination == 'excess') {
      final expired = await Navigator.push<bool>(
        context,
        MaterialPageRoute(
          builder: (_) => FlowExcessPage(
            accessToken: widget.accessToken,
            orderId: row['id'],
            clientFactory: widget.clientFactory,
          ),
        ),
      );
      if (mounted && expired == true) {
        _expired = true;
        Navigator.pop(context, true);
        return;
      }
    }
    if (mounted && !_expired) await _load(_page);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Intentos de Flow')),
    body: ListView(
      padding: const EdgeInsets.all(20),
      children: [
        const Text(
          'Seguimiento de intentos de Flow, su resultado y las consultas realizadas.',
        ),
        const SizedBox(height: 16),
        DropdownButtonFormField<String>(
          initialValue: _state,
          decoration: const InputDecoration(labelText: 'Mostrar'),
          items:
              const {
                    'attention': 'Por revisar',
                    'all': 'Todos',
                    'pending': 'Pendientes',
                    'unknown': 'Sin confirmar',
                    'review': 'Requieren revisión',
                    'excess': 'Excedentes',
                    'paid': 'Pagados',
                    'rejected': 'Rechazados',
                    'cancelled': 'Anulados',
                  }.entries
                  .map(
                    (entry) => DropdownMenuItem(
                      value: entry.key,
                      child: Text(entry.value),
                    ),
                  )
                  .toList(),
          onChanged: _busy
              ? null
              : (value) {
                  if (value != null) {
                    setState(() => _state = value);
                    _load();
                  }
                },
        ),
        const SizedBox(height: 12),
        TextField(
          controller: _search,
          enabled: !_busy,
          onSubmitted: (_) => _load(),
          decoration: InputDecoration(
            labelText: 'Buscar alumna',
            suffixIcon: IconButton(
              icon: const Icon(Icons.search),
              onPressed: _busy ? null : () => _load(),
            ),
          ),
        ),
        Align(
          alignment: Alignment.centerRight,
          child: TextButton.icon(
            icon: const Icon(Icons.refresh),
            label: const Text('Actualizar'),
            onPressed: _busy ? null : () => _load(_page),
          ),
        ),
        if (_busy) const LinearProgressIndicator(),
        if (_error != null)
          Text(
            _error!,
            style: TextStyle(color: Theme.of(context).colorScheme.error),
          ),
        if (_loaded && _rows.isEmpty)
          const Text('No hay intentos en esta consulta.'),
        for (final row in _rows)
          Card.outlined(
            margin: const EdgeInsets.only(top: 12),
            child: InkWell(
              onTap: _busy ? null : () => _open(row),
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
                    Text(_money(row['amount'])),
                    const SizedBox(height: 12),
                    ChargeStatusBadge(
                      status: _colorState(
                        row['state'],
                        row['excess_resolution']?['closed'] == true,
                      ),
                      label: row['state_name'],
                    ),
                    const SizedBox(height: 12),
                    Text('Creado: ${row['created_at_display']}'),
                    const SizedBox(height: 8),
                    const Text('Revisar intento'),
                  ],
                ),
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

class _ReviewDialog extends StatefulWidget {
  const _ReviewDialog({required this.selected, required this.call});
  final Map<String, dynamic> selected;
  final _Call call;
  @override
  State<_ReviewDialog> createState() => _ReviewDialogState();
}

class _ReviewDialogState extends State<_ReviewDialog> {
  Map<String, dynamic>? _order;
  List<Map<String, dynamic>> _history = [];
  String? _error, _result;
  bool _busy = false;
  bool get _active => mounted && (ModalRoute.of(context)?.isCurrent ?? false);
  String get _path => '/api/pagos/flow/ordenes/${widget.selected['id']}/';
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_active) _run(_load);
    });
  }

  Future<void> _load() async {
    final data = await widget.call('GET', _path);
    if (!_active) return;
    final row = data['order'];
    final history = data['history'];
    if (!_valid(row) ||
        row['id'] != widget.selected['id'] ||
        row['amount'] != widget.selected['amount'] ||
        history is! List ||
        history.length > 20 ||
        !history.every(
          (item) =>
              item is Map<String, dynamic> &&
              item['action'] is String &&
              item['code'] is String &&
              item['at'] is String,
        ))
      throw const FormatException();
    setState(() {
      _order = Map<String, dynamic>.from(row);
      _history = List<Map<String, dynamic>>.from(history);
    });
  }

  Future<void> _verify() async {
    final data = await widget.call('POST', '${_path}consultar/', {});
    if (!_active) return;
    if (data['verification_confirmed'] is! bool ||
        data['order'] is! Map ||
        data['order']['id'] != widget.selected['id'])
      throw const FormatException();
    await _load();
    if (_active)
      setState(
        () => _result = data['verification_confirmed'] == true
            ? 'Consulta completada.'
            : 'No se pudo confirmar el resultado. El intento se conserva para revisión.',
      );
  }

  Future<void> _run(Future<void> Function() action) async {
    if (_busy || !_active) return;
    setState(() {
      _busy = true;
      _error = null;
      _result = null;
      _order = null;
      _history = [];
    });
    try {
      await action();
    } catch (error) {
      if (_active) setState(() => _error = _message(error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  String _action(String action) =>
      const {
        'reserved': 'Intento registrado',
        'created': 'Orden creada',
        'creation_rejected': 'Creación rechazada',
        'creation_unconfirmed': 'Creación sin confirmar',
        'admin_email_review': 'Revisión administrativa del correo',
        'admin_recheck': 'Consulta solicitada por Administración',
        'scheduled_recheck': 'Reconsulta automática',
        'scheduled_probe': 'Comprobación funcional automática',
        'verification_unconfirmed': 'Consulta sin confirmar',
        'verified_paid': 'Pago verificado',
        'verified_pending': 'Pendiente confirmado',
        'verified_rejected': 'Rechazo confirmado',
        'verified_cancelled': 'Anulación confirmada',
        'verified_excess': 'Pago excedente',
        'mismatch': 'Datos requieren revisión',
        'stale_status': 'Se conservó el pago confirmado',
      }[action] ??
      'Actualización del seguimiento';

  @override
  Widget build(BuildContext context) {
    final order = _order;
    return AlertDialog(
      title: const Text('Revisión del intento'),
      scrollable: true,
      content: SizedBox(
        width: 440,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (_busy) const LinearProgressIndicator(),
            if (_error != null)
              Text(
                _error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            if (order != null) ...[
              Text(
                order['student_name'],
                style: Theme.of(context).textTheme.titleMedium,
              ),
              const SizedBox(height: 8),
              Text(order['concept']),
              Text(_money(order['amount'])),
              const SizedBox(height: 12),
              ChargeStatusBadge(
                status: _colorState(
                  order['state'],
                  order['excess_resolution']?['closed'] == true,
                ),
                label: order['state_name'],
              ),
              const SizedBox(height: 16),
              Text('Apoderado: ${order['requested_by_name']}'),
              Text('Creado: ${order['created_at_display']}'),
              Text('Vigencia inicial: ${order['expires_at_display']}'),
              if (order['state'] == 'excess')
                const Padding(
                  padding: EdgeInsets.only(top: 12),
                  child: Text(
                    'El excedente no genera otro abono. Consulta su seguimiento y las devoluciones verificadas.',
                  ),
                ),
              const SizedBox(height: 16),
              const Text(
                'Seguimiento',
                style: TextStyle(fontWeight: FontWeight.w600),
              ),
              for (final event in _history)
                Padding(
                  padding: const EdgeInsets.only(top: 10),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(_action(event['action'])),
                      Text(event['at']),
                      if ((event['code'] as String).startsWith('provider_'))
                        Text('Diagnóstico: ${event['code']}'),
                    ],
                  ),
                ),
            ],
            if (_result != null)
              Padding(
                padding: const EdgeInsets.only(top: 16),
                child: Text(_result!),
              ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('Cerrar'),
        ),
        if (order != null)
          if (order['state'] == 'excess')
            OutlinedButton(
              onPressed: _busy ? null : () => Navigator.pop(context, 'excess'),
              child: const Text('Conciliar excedente'),
            ),
        if (order != null)
          FilledButton(
            onPressed: _busy ? null : () => _run(_verify),
            child: const Text('Comprobar estado'),
          )
        else if (!_busy)
          TextButton(
            onPressed: () => _run(_load),
            child: const Text('Cargar intento'),
          ),
      ],
    );
  }
}
