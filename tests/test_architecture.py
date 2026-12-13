from watchdog.architecture import architecture_links

def test_resolves_local_imported_call_only(tmp_path):
    (tmp_path/'engine.py').write_text('def analyze():\n    return 1\n')
    (tmp_path/'api.py').write_text('from engine import analyze\n\ndef run():\n    return analyze()\n')
    (tmp_path/'other.py').write_text('from engine import analyze\ndef run(analyze):\n    return analyze()\n')
    links=architecture_links(tmp_path,['engine.py','api.py','other.py'])
    assert links==[{'from':'api.py','to':'engine.py','line':4,'label':'calls analyze','kind':'call'}]
