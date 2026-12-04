"""Process queued contribution submissions (see ietf/fgtida/submission_jobs.py)."""
import os
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections


class Command(BaseCommand):
    help = 'Check, convert and archive queued contribution submissions.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=5, help='Jobs per pass.')
        parser.add_argument('--loop', action='store_true', help='Keep running, polling every few seconds.')
        parser.add_argument('--interval', type=float, default=3.0)

    def handle(self, *args, **options):
        from ietf.fgtida.submission_jobs import run_once
        if not options['loop']:
            self.stdout.write(f'Processed {run_once(options["limit"])} submission(s).')
            return
        try:
            os.nice(10)  # Page requests take precedence.
        except (AttributeError, OSError):
            pass
        # One line at start so the service log shows the worker is running.
        self.stdout.write(f'Submission worker started (pid {os.getpid()}, checking every {options["interval"]:g}s).')
        self.stdout.flush()
        while True:
            close_old_connections()
            try:
                handled = run_once(options['limit'])
            except Exception as error:  # Database restarts etc.: wait and retry.
                detail = (str(error).strip().splitlines() or [''])[0][:200]
                self.stderr.write(f'Submission worker pass failed: {type(error).__name__}: {detail}; retrying.')
                handled = 0
                time.sleep(10)
            if handled:
                self.stdout.write(f'Submission worker processed {handled} submission(s).')
                self.stdout.flush()
            else:
                time.sleep(options['interval'])
