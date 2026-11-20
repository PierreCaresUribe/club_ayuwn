typedef StudentCategoryChoice = ({String code, String name});

List<StudentCategoryChoice> parseStudentCategories(dynamic values) {
  if (values is! List || values.isEmpty) throw const FormatException();
  final seen = <String>{};
  return [
    for (final value in values)
      switch (value) {
        {'code': final String code, 'name': final String name}
            when code.isNotEmpty && name.isNotEmpty && seen.add(code) =>
          (code: code, name: name),
        _ => throw const FormatException(),
      },
  ];
}
