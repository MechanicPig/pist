from berries.utils import format_error


def test_format_error_includes_only_the_current_message_and_notes() -> None:
    cause = ValueError('inner')
    cause.add_note('inner note')
    error = OSError('first line\nsecond line')
    error.__cause__ = cause
    assert format_error(error) == 'first line\nsecond line'
    error.add_note('field\nrecord')
    error.add_note('file')
    assert format_error(error) == 'first line\nsecond line\nfield\nrecord\nfile'
    assert format_error(error, message='summary') == 'summary\nfield\nrecord\nfile'
    assert error.__notes__ == ['field\nrecord', 'file']
