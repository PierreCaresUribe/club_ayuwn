import 'package:flutter/material.dart';

import 'appearance.dart';
import 'home_dashboard.dart';
import 'notice_inbox_controller.dart';

enum ClubModule {
  finances,
  people,
  students,
  notices,
  training,
  absences,
  charges,
  tariffs,
  accounts,
  assignments,
  notifications,
  notificationProbe,
}

enum _Section {
  home,
  students,
  activity,
  notices,
  charges,
  finances,
  management,
}

/// A single inner navigator keeps module app bars and Back behavior intact.
/// Switching sections disposes the previous stack; private pages are not cached.
class ClubShell extends StatefulWidget {
  const ClubShell({
    super.key,
    required this.role,
    required this.buildModule,
    required this.onLogout,
    required this.onSessionExpired,
    this.showNotificationProbe = false,
    this.inbox,
  });

  final String role;
  final Widget Function(ClubModule) buildModule;
  final VoidCallback onLogout;
  final VoidCallback onSessionExpired;
  final bool showNotificationProbe;
  final NoticeInboxController? inbox;

  @override
  State<ClubShell> createState() => _ClubShellState();
}

class _ClubShellState extends State<ClubShell> {
  int _lastOpening = -1;

  @override
  void initState() {
    super.initState();
    widget.inbox?.addListener(_inboxChanged);
    WidgetsBinding.instance.addPostFrameCallback((_) => _inboxChanged());
  }

  @override
  void dispose() {
    widget.inbox?.removeListener(_inboxChanged);
    super.dispose();
  }

  void _inboxChanged() {
    if (!mounted) return;
    setState(() {});
    final inbox = widget.inbox;
    if (inbox == null ||
        inbox.opening == null ||
        _lastOpening == inbox.openingSequence)
      return;
    _lastOpening = inbox.openingSequence;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && _knownRole) _select(_Section.notices);
    });
  }

  Widget _noticeIcon(IconData icon) => Badge(
    key: const ValueKey('notice-unread-badge'),
    isLabelVisible: (widget.inbox?.unreadCount ?? 0) > 0,
    label: Text(
      (widget.inbox?.unreadCount ?? 0) > 99
          ? '99+'
          : '${widget.inbox?.unreadCount ?? 0}',
    ),
    child: Icon(icon),
  );

  Widget _destinationIcon(_Destination item) => item.section == _Section.notices
      ? _noticeIcon(item.icon)
      : Icon(item.icon);
  final _navigator = GlobalKey<NavigatorState>();
  _Section _selected = _Section.home;
  var _navigationEpoch = 0;
  bool get _admin => widget.role == 'super_admin';
  bool get _guardian => widget.role == 'guardian';
  bool get _knownRole => _admin || _guardian || widget.role == 'teacher';

  List<_Destination> get _destinations => [
    const _Destination(_Section.home, 'Inicio', Icons.home_outlined),
    if (_knownRole) ...[
      _Destination(
        _Section.students,
        _admin
            ? 'Personas'
            : _guardian
            ? 'Mis alumnas'
            : 'Alumnas',
        Icons.groups_outlined,
      ),
      if (!_guardian)
        const _Destination(
          _Section.activity,
          'Actividad',
          Icons.event_outlined,
        ),
      const _Destination(_Section.notices, 'Avisos', Icons.campaign_outlined),
      if (_guardian)
        const _Destination(
          _Section.charges,
          'Mis cobros',
          Icons.receipt_long_outlined,
        ),
    ],
    if (_admin)
      const _Destination(
        _Section.finances,
        'Finanzas',
        Icons.account_balance_wallet_outlined,
      )
    else
      const _Destination(_Section.management, 'Más', Icons.menu_rounded),
  ];

  Future<void> _openModule(ClubModule module) =>
      _openPage((_) => widget.buildModule(module));

  Future<void> _openSettings() => _openPage((_) => _management());

  Future<void> _openPage(WidgetBuilder builder) async {
    final epoch = _navigationEpoch;
    final expired = await _navigator.currentState!.push<bool>(
      MaterialPageRoute(builder: builder),
    );
    if (mounted && epoch == _navigationEpoch && expired == true) {
      widget.onSessionExpired();
    }
  }

  Future<void> _select(_Section section) async {
    FocusManager.instance.primaryFocus?.unfocus();
    final epoch = ++_navigationEpoch;
    _navigator.currentState!.popUntil((route) => route.isFirst);
    setState(() => _selected = section);
    if (section == _Section.home) return;
    final expired = await _navigator.currentState!.push<bool>(
      MaterialPageRoute(
        builder: (_) => switch (section) {
          _Section.students => widget.buildModule(
            _admin ? ClubModule.people : ClubModule.students,
          ),
          _Section.notices => widget.buildModule(ClubModule.notices),
          _Section.charges => widget.buildModule(ClubModule.charges),
          _Section.finances => widget.buildModule(ClubModule.finances),
          _Section.activity => _activity(),
          _Section.management => _management(),
          _Section.home => throw StateError('Home is the root route'),
        },
      ),
    );
    if (!mounted || epoch != _navigationEpoch) return;
    if (expired == true) {
      widget.onSessionExpired();
    } else {
      setState(() => _selected = _Section.home);
    }
  }

  Widget _activity() => _Hub(
    title: 'Actividad',
    description: 'Entrenamientos y seguimiento de ausencias.',
    children: [
      _tile(
        'Entrenamientos',
        'Clases, asistencia y programación.',
        Icons.event_outlined,
        () => _openModule(ClubModule.training),
      ),
      _tile(
        'Avisos de ausencia',
        'Consulta los avisos de las familias.',
        Icons.event_note_outlined,
        () => _openModule(ClubModule.absences),
      ),
    ],
  );

  Widget _management() => _Hub(
    title: _admin ? 'Configuración' : 'Más',
    description: _admin
        ? 'Preferencias de tu cuenta y este dispositivo.'
        : 'Otras funciones y preferencias de tu cuenta.',
    children: [
      if (_guardian) ...[
        _tile(
          'Entrenamientos',
          'Clases de tus alumnas vinculadas.',
          Icons.event_outlined,
          () => _openModule(ClubModule.training),
        ),
        _tile(
          'Avisos de ausencia',
          'Informa una ausencia sin modificar la asistencia.',
          Icons.event_note_outlined,
          () => _openModule(ClubModule.absences),
        ),
      ],
      const _GroupTitle('Preferencias'),
      if (AppearanceScope.maybeOf(context) != null)
        _tile(
          _admin ? 'Apariencia' : 'Configuración',
          'Apariencia clara u oscura en este dispositivo.',
          Icons.settings_outlined,
          () => _navigator.currentState!.push<void>(
            MaterialPageRoute(builder: (_) => const AppearanceSettingsPage()),
          ),
        ),
      _tile(
        'Notificaciones',
        'Permisos y avisos en este dispositivo.',
        Icons.notifications_outlined,
        () => _openModule(ClubModule.notifications),
      ),
      if (_admin && widget.showNotificationProbe)
        _tile(
          'Prueba de notificaciones',
          'Herramienta de desarrollo.',
          Icons.science_outlined,
          () => _openModule(ClubModule.notificationProbe),
        ),
      const SizedBox(height: 12),
      OutlinedButton.icon(
        onPressed: widget.onLogout,
        icon: const Icon(Icons.logout),
        label: const Text('Cerrar sesión'),
      ),
    ],
  );

  Widget _tile(
    String title,
    String description,
    IconData icon,
    VoidCallback action,
  ) => Card.outlined(
    margin: const EdgeInsets.only(bottom: 12),
    clipBehavior: Clip.antiAlias,
    child: ListTile(
      contentPadding: const EdgeInsets.symmetric(horizontal: 20, vertical: 10),
      leading: Icon(icon, color: Theme.of(context).colorScheme.primary),
      title: Text(title),
      subtitle: Text(description),
      trailing: const Icon(Icons.chevron_right),
      onTap: action,
    ),
  );

  Widget _home() {
    final roleLabel = switch (widget.role) {
      'super_admin' => 'Administración',
      'teacher' => 'Docente',
      'guardian' => 'Apoderado',
      _ => 'Cuenta sin rol habilitado',
    };
    final actions = <HomeAction>[
      if (_knownRole) ...[
        (
          _admin ? 'Personas del club' : 'Consultar alumnas',
          _admin
              ? 'Alumnas, apoderados y docentes'
              : _guardian
              ? 'Fichas de tus alumnas vinculadas'
              : 'Fichas y seguimiento deportivo',
          Icons.groups_outlined,
          () => _select(_Section.students),
        ),
        (
          'Avisos del club',
          'Comunicaciones para tu comunidad',
          Icons.campaign_outlined,
          () => _select(_Section.notices),
        ),
        (
          'Entrenamientos',
          'Calendario y asistencia',
          Icons.event_outlined,
          () => _openModule(ClubModule.training),
        ),
        if (_guardian)
          (
            'Mis cobros',
            'Pendientes y detalle de pagos',
            Icons.receipt_long_outlined,
            () => _select(_Section.charges),
          ),
        if (_admin)
          (
            'Finanzas del club',
            'Tarifas, cobros y pagos',
            Icons.account_balance_wallet_outlined,
            () => _select(_Section.finances),
          ),
        if (widget.role == 'teacher')
          (
            'Avisos de ausencia',
            'Información de las familias',
            Icons.event_note_outlined,
            () => _openModule(ClubModule.absences),
          ),
      ],
    ];
    return _Hub(
      title: 'Club Ayüwn',
      description: roleLabel,
      actions: [
        if (_admin)
          IconButton(
            tooltip: 'Configuración',
            onPressed: _openSettings,
            icon: const Icon(Icons.settings_outlined),
          ),
        if (MediaQuery.sizeOf(context).width < 900) const DesktopThemeToggle(),
        if (_knownRole)
          IconButton(
            tooltip: 'Avisos pendientes',
            onPressed: () => _select(_Section.notices),
            icon: _noticeIcon(Icons.notifications_outlined),
          ),
        if (MediaQuery.sizeOf(context).width < 900)
          IconButton(
            tooltip: 'Cerrar sesión',
            onPressed: widget.onLogout,
            icon: const Icon(Icons.logout),
          ),
      ],
      showDescription: false,
      children: [
        HomeWelcome(
          role: roleLabel,
          title: 'Tu club, en un solo lugar',
          description: switch (widget.role) {
            'super_admin' =>
              'Organiza las personas, la actividad y las finanzas del club.',
            'teacher' =>
              'Acompaña a tus alumnas y organiza la actividad de tus grupos.',
            'guardian' => 'Acompaña su progreso y mantente al día con el club.',
            _ =>
              'Solicita a Administración que revise los permisos de tu cuenta.',
          },
        ),
        if (_knownRole) ...[
          const SizedBox(height: 20),
          HomeNoticeSummary(
            unread: widget.inbox?.unreadCount,
            onOpen: () => _select(_Section.notices),
          ),
          const SizedBox(height: 28),
          Text(
            'Accesos directos',
            style: Theme.of(context).textTheme.titleLarge
                ?.copyWith(fontWeight: FontWeight.w600),
          ),
          const SizedBox(height: 14),
          HomeActionGrid(actions: actions),
        ],
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final wide = MediaQuery.sizeOf(context).width >= 900;
    final destinations = _destinations;
    final index = destinations.indexWhere((item) => item.section == _selected);
    return Scaffold(
      resizeToAvoidBottomInset: false,
      body: Row(
        children: [
          if (wide)
            SafeArea(
              child: NavigationRail(
                key: const ValueKey('club-side-navigation'),
                extended: true,
                minExtendedWidth: 220,
                scrollable: true,
                leading: const Padding(
                  padding: EdgeInsets.symmetric(vertical: 24),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Text(
                        'Club Ayüwn',
                        style: TextStyle(
                          fontSize: 22,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      SizedBox(height: 12),
                      DesktopThemeToggle(showLabel: true),
                    ],
                  ),
                ),
                trailing: Padding(
                  padding: const EdgeInsets.only(top: 24),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      if (_admin)
                        TextButton.icon(
                          onPressed: _openSettings,
                          icon: const Icon(Icons.settings_outlined),
                          label: const Text('Configuración'),
                        ),
                      Tooltip(
                        message: 'Cerrar sesión',
                        child: TextButton.icon(
                          onPressed: widget.onLogout,
                          icon: const Icon(Icons.logout),
                          label: const Text('Cerrar sesión'),
                        ),
                      ),
                    ],
                  ),
                ),
                selectedIndex: index,
                onDestinationSelected: (value) =>
                    _select(destinations[value].section),
                destinations: [
                  for (final item in destinations)
                    NavigationRailDestination(
                      icon: _destinationIcon(item),
                      label: Text(item.label),
                    ),
                ],
              ),
            ),
          if (wide) const VerticalDivider(width: 1),
          Expanded(
            child: NavigatorPopHandler<bool>(
              onPopWithResult: (result) => _navigator.currentState!.pop(result),
              child: Navigator(
                key: _navigator,
                onGenerateRoute: (_) => MaterialPageRoute<bool>(
                  builder: (_) => widget.inbox == null
                      ? _home()
                      : ListenableBuilder(
                          listenable: widget.inbox!,
                          builder: (_, _) => _home(),
                        ),
                ),
              ),
            ),
          ),
        ],
      ),
      bottomNavigationBar: wide || MediaQuery.viewInsetsOf(context).bottom > 0
          ? null
          : NavigationBar(
              key: const ValueKey('club-bottom-navigation'),
              selectedIndex: index,
              onDestinationSelected: (value) =>
                  _select(destinations[value].section),
              destinations: [
                for (final item in destinations)
                  NavigationDestination(
                    icon: _destinationIcon(item),
                    label: item.label,
                  ),
              ],
            ),
    );
  }
}

class _Destination {
  const _Destination(this.section, this.label, this.icon);
  final _Section section;
  final String label;
  final IconData icon;
}

class _Hub extends StatelessWidget {
  const _Hub({
    required this.title,
    required this.description,
    required this.children,
    this.actions,
    this.showDescription = true,
  });
  final String title;
  final String description;
  final List<Widget> children;
  final List<Widget>? actions;
  final bool showDescription;

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: Theme.of(context).colorScheme.surfaceContainerLowest,
    appBar: AppBar(title: Text(title), actions: actions),
    body: SafeArea(
      top: false,
      child: Align(
        alignment: Alignment.topCenter,
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 1100),
          child: ListView(
            padding: const EdgeInsets.all(24),
            children: [
              if (showDescription) ...[
                Text(
                  description,
                  style: Theme.of(context).textTheme.titleMedium
                      ?.copyWith(color: Theme.of(context).colorScheme.primary),
                ),
                const SizedBox(height: 24),
              ],
              ...children,
            ],
          ),
        ),
      ),
    ),
  );
}

class _GroupTitle extends StatelessWidget {
  const _GroupTitle(this.title);
  final String title;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 8, bottom: 12),
    child: Text(title, style: Theme.of(context).textTheme.titleLarge),
  );
}
