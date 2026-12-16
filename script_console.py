"""Instrument synchronous function bodies without rewriting strings or comments."""


def tokens(source):
    index = 0
    while index < len(source):
        start = index
        char = source[index]
        if char == '#':
            index = source.find('\n', index)
            if index < 0:
                index = len(source)
            kind = 'comment'
        elif char in ('"', "'"):
            quote = char * 3 if source.startswith(char * 3, index) else char
            index += len(quote)
            while index < len(source):
                if source[index] == '\\':
                    index += 2
                elif source.startswith(quote, index):
                    index += len(quote)
                    break
                else:
                    index += 1
            kind = 'string'
        elif char.isalpha() or char == '_':
            index += 1
            while index < len(source) and (source[index].isalnum() or source[index] == '_'):
                index += 1
            kind = 'word'
        elif source.startswith('\\\n', index):
            index += 2
            kind = 'continuation'
        else:
            index += 1
            kind = 'char'
        yield kind, source[start:index]


def instrument_body(source):
    """A return is complete only after its expression has evaluated successfully.

    Local function/lambda definitions and await need separate completion tracking;
    reject them explicitly rather than silently misreporting execution success.
    """
    result = []
    returning = False
    has_value = False
    depth = 0
    for kind, text in tokens(source.replace('\r\n', '\n')):
        if kind == 'word' and (text in ('func', 'await') or text.startswith('__ge_')):
            raise ValueError('Local func / await / __ge_ names are not supported in synchronous console code')
        if returning and depth == 0 and (kind == 'comment' or text in ('\n', ';')):
            result.append(')' if has_value else 'null)')
            returning = False
        if kind == 'word' and text == 'return':
            result.append('return __ge_finish(')
            returning = True
            has_value = False
            depth = 0
            continue
        if returning:
            if kind == 'char' and text in ('(', '[', '{'):
                depth += 1
            elif kind == 'char' and text in (')', ']', '}'):
                depth -= 1
            if kind not in ('comment', 'continuation') and text.strip():
                has_value = True
        result.append(text)
    if returning:
        result.append(')' if has_value else 'null)')
    return capture_prints(''.join(result))


def capture_prints(source):
    """Capture bare print calls even in templates compiled without stdout support."""
    items = list(tokens(source))
    output, closing = [], []
    previous = ''
    pending = False
    for index, (kind, text) in enumerate(items):
        following = next((t for k, t in items[index + 1:] if t.strip() and k != 'comment'), '')
        if kind == 'word' and text == 'print' and previous != '.' and following == '(':
            output.append('__ge_print')
            pending = True
        elif text == '(' and kind == 'char':
            closing.append(pending)
            output.append('([' if pending else '(')
            pending = False
        elif text == ')' and kind == 'char':
            output.append('])' if closing and closing.pop() else ')')
        else:
            output.append(text)
        if text.strip() and kind != 'comment':
            previous = text
    return ''.join(output)
