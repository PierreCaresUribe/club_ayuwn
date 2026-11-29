import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'accounts_page.dart';
import 'students_page.dart';

/// One administrative entry. Only the visible list is mounted/requested.
class PeoplePage extends StatefulWidget {
  const PeoplePage({
    super.key,
    required this.accessToken,
    this.clientFactory,
    this.assignmentBuilder,
  });
  final String accessToken;
  final http.Client Function()? clientFactory;
  final WidgetBuilder? assignmentBuilder;

  @override
  State<PeoplePage> createState() => _PeoplePageState();
}

class _PeoplePageState extends State<PeoplePage> {
  int _section = 0;

  Future<void> _assignments() async {
    final expired = await Navigator.of(context)
        .push<bool>(MaterialPageRoute(builder: widget.assignmentBuilder!));
    if (mounted && expired == true) Navigator.of(context).pop(true);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: Theme.of(context).colorScheme.surfaceContainerLow,
    appBar: AppBar(title: const Text('Personas')),
    body: SafeArea(
      top: false,
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
            child: SizedBox(
              width: 640,
              child: Center(
                child: SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: SegmentedButton<int>(
                    showSelectedIcon: false,
                    segments: const [
                      ButtonSegment(value: 0, label: Text('Alumnas')),
                      ButtonSegment(value: 1, label: Text('Apoderados')),
                      ButtonSegment(value: 2, label: Text('Docentes')),
                    ],
                    selected: {_section},
                    onSelectionChanged: (value) =>
                        setState(() => _section = value.single),
                  ),
                ),
              ),
            ),
          ),
          if (_section == 2 && widget.assignmentBuilder != null)
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 20),
              child: Align(
                alignment: Alignment.centerRight,
                child: TextButton.icon(
                  onPressed: _assignments,
                  icon: const Icon(Icons.event_available_outlined),
                  label: const Text('Asignaciones a grupos'),
                ),
              ),
            ),
          Expanded(
            child: KeyedSubtree(
              key: ValueKey(_section),
              child: _section == 0
                  ? StudentsPage(
                      accessToken: widget.accessToken,
                      canManageGuardianships: true,
                      embedded: true,
                      clientFactory: widget.clientFactory,
                    )
                  : AccountsPage(
                      accessToken: widget.accessToken,
                      embedded: true,
                      initialRole: _section == 1 ? 'guardian' : 'teacher',
                      clientFactory: widget.clientFactory,
                    ),
            ),
          ),
        ],
      ),
    ),
  );
}
