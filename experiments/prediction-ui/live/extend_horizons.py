"""Build new horizons from measured labels, without changing the existing models."""
import pathlib
import collect_predict as c

if __name__ == '__main__':
    out = pathlib.Path('horizon-output'); out.mkdir(exist_ok=True)
    raw = c.fetch('AWS minute', 'https://apihub.kma.go.kr/api/typ01/cgi-bin/url/nph-aws2_min',
        {'tm1': '202508130000', 'tm2': '202508132359', 'stn': '108', 'disp': '0', 'help': '1'}, 4*1024**2)
    (out/'aws-schema.txt').write_bytes(raw)
    text = raw.decode('euc-kr', errors='replace')
    print('\n'.join(text.splitlines()[:65]))
