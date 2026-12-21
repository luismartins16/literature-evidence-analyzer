"""Conservative, local release-tree check. Not a complete secret or legal audit."""
from pathlib import Path
import argparse
import hashlib
import json
import re

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED = {'.git','.venv','venv','__pycache__','.pytest_cache','.ruff_cache','data','demo-output','audit-output','build','dist','htmlcov'}
ALLOWED_SUFFIXES = {'.py','.md','.txt','.toml','.ini','.yml','.yaml','.json','.ps1','.example'}
PATTERNS = {
    'possible API credential': re.compile(r'\bsk-[A-Za-z0-9_-]{20,}'),
    'absolute Windows path': re.compile(r'(?<![A-Za-z0-9])[A-Za-z]:[\\/]'),
    'absolute user home': re.compile(r'/(?:Users|home)/[A-Za-z0-9_.-]+/'),
    'private key material': re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),
}


def inspect_public_tree(root=ROOT):
    manifest,findings = [],[]
    excluded=0
    for path in sorted(root.rglob('*')):
        if not path.is_file():
            continue
        rel=path.relative_to(root)
        if any(part in EXCLUDED or part.endswith('.egg-info') for part in rel.parts):
            excluded+=1
            continue
        if path.is_symlink():
            findings.append({'file':rel.as_posix(),'problem':'symbolic link requires explicit review'})
            continue
        if path.name=='.env' or (path.name.startswith('.env.') and path.name!='.env.example'):
            findings.append({'file':rel.as_posix(),'problem':'credential configuration must not be published'})
            continue
        if path.suffix not in ALLOWED_SUFFIXES and path.name!='.gitignore':
            findings.append({'file':rel.as_posix(),'problem':'unexpected release file type'})
            continue
        content=path.read_bytes()
        try:
            text=content.decode('utf-8-sig')
        except UnicodeDecodeError:
            findings.append({'file':rel.as_posix(),'problem':'unexpected binary content'})
            continue
        for label,pattern in PATTERNS.items():
            if pattern.search(text):
                findings.append({'file':rel.as_posix(),'problem':label})
        manifest.append({'path':rel.as_posix(),'bytes':len(content),'sha256':hashlib.sha256(content).hexdigest()})
    return {'files':manifest,'findings':findings,'excluded_runtime_files':excluded,
            'scope':'Selected source tree only; excluded runtime data and absent Git history are not certified safe.'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',type=Path)
    args=parser.parse_args()
    result=inspect_public_tree()
    if args.manifest:
        args.manifest.parent.mkdir(parents=True,exist_ok=True)
        args.manifest.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps({'source_files':len(result['files']),'findings':result['findings'],
                      'excluded_runtime_files':result['excluded_runtime_files']},indent=2))
    raise SystemExit(1 if result['findings'] else 0)


if __name__=='__main__':
    main()
