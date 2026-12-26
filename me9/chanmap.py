"""Logging-channel RAM addresses for any ME9 program the bench runs.

  * the eight P1 programs: their logging file (ME9_Logging_Library, logcheck.PROGS);
  * any other program (P020G200 3X25T00, PS50F100 Focus RS ...): the addresses carried from the
    P1 programs by code matching, xport.py's votes, kept in me9/xport/<program>.csv. Made with
        python me9/xport.py IMAGE me9/xport/<program>.csv
    Only rows with a winning address are used; where the votes split (others column) the
    majority is taken.

channels(program) -> [{name, desc, address, word}]; addresses(program) -> {name: address}.
"""
import csv
import os

HERE = os.path.dirname(os.path.abspath(__file__))
XPORT = os.path.join(HERE, 'xport')


def channels(program):
    import logcheck
    if program in logcheck.PROGS:
        return logcheck.load_xml(logcheck.PROGS[program][1])[1]
    p = os.path.join(XPORT, program + '.csv')
    if not os.path.exists(p):
        raise KeyError('no logging file and no xport table for %s (run xport.py)' % program)
    out = []
    for r in csv.DictReader(open(p)):
        if r['address']:
            out.append(dict(name=r['name'], desc=r['desc'], address=int(r['address'], 16),
                            word=r['word'] == 'True'))
    return out


def source(program):
    import logcheck
    if program in logcheck.PROGS:
        return logcheck.load_xml(logcheck.PROGS[program][1])[0]
    return os.path.join(XPORT, program + '.csv')


def addresses(program):
    return {c['name']: c['address'] for c in channels(program)}
