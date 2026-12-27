# Copyright The IETF Trust 2010-2020, All Rights Reserved
# -*- coding: utf-8 -*-


# Simplified interface to os.popen3()

def pipe(cmd, str=None):
    """Run a command (a string or an argument list) and return (code, out, err).

    Strings are split into arguments; no shell is involved, so file names and
    other values can never be interpreted as shell syntax.
    """
    import shlex
    from subprocess import Popen, PIPE
    arguments = shlex.split(cmd) if isinstance(cmd, type('')) else list(cmd)
    bufsize = 4096
    MAX = 65536*16

    if str and len(str) > 4096:                 # XXX: Hardcoded Linux 2.4, 2.6 pipe buffer size
        bufsize = len(str)

    try:
        process = Popen(arguments, stdin=PIPE, stdout=PIPE, stderr=PIPE, bufsize=bufsize)
    except OSError as error:
        # Same result as a shell reporting a missing or unusable program.
        return (127, b"", f"{arguments[0]}: {error.strerror}".encode())

    with process as pipe:
        if not str is None:
            pipe.stdin.write(str)
            pipe.stdin.close()

        out = b""
        err = b""
        while True:
            str = pipe.stdout.read()
            if str:
                out += str
            code = pipe.poll()
            if code != None:
                err = pipe.stderr.read()
                break
            if len(out) >= MAX:
                err = "Output exceeds %s bytes and has been truncated" % MAX
                break

    return (code, out, err)
