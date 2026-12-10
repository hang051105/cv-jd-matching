"""Unambiguous Vietnamese labels for existing IT concepts, not new concepts.

Runtime-derived labels preserve pinned concept IDs and original source spans.
Specific types (system testing, code review) are never inferred from generic verbs.
"""
LABELS = {
    'bảo mật ứng dụng': 'Application Security',
    'bảo mật dữ liệu': 'Data Security',
    'kiểm thử': 'Software Testing',
    'tối ưu hiệu năng': 'Performance Optimization',
}
