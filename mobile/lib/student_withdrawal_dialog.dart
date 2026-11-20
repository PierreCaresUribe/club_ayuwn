import 'package:flutter/material.dart';

Future<String?> askStudentWithdrawal(BuildContext context) {
  final form = GlobalKey<FormState>();
  String draft = '';
  return showDialog<String>(
    context: context,
    builder: (context) => AlertDialog(
      title: const Text('Retirar alumna'),
      content: SingleChildScrollView(
        child: Form(
          key: form,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'Se finalizará la matrícula y se retirará el acceso de docentes y apoderados a esta alumna. La ficha y el historial se conservarán.',
              ),
              const SizedBox(height: 16),
              TextFormField(
                key: const ValueKey('student-withdrawal-reason'),
                maxLength: 300,
                maxLines: 3,
                decoration: const InputDecoration(
                  labelText: 'Motivo del retiro',
                ),
                onChanged: (value) => draft = value,
                validator: (value) => value == null || value.trim().isEmpty
                    ? 'Escribe el motivo del retiro.'
                    : null,
              ),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('Cancelar'),
        ),
        FilledButton(
          key: const ValueKey('confirm-student-withdrawal'),
          style: FilledButton.styleFrom(
            backgroundColor: Theme.of(context).colorScheme.error,
            foregroundColor: Theme.of(context).colorScheme.onError,
          ),
          onPressed: () {
            if (form.currentState!.validate())
              Navigator.pop(context, draft.trim());
          },
          child: const Text('Confirmar retiro'),
        ),
      ],
    ),
  );
}
