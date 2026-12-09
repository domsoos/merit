"""Derive controls from the verified originals; never edit previous attempts."""
import ast


def once(source, old, new):
    if source.count(old) != 1:
        raise ValueError('COMPLETION_CONTROL_ANCHOR_CHANGED')
    return source.replace(old, new, 1)


def transform(name, source):
    if name == 'continue_context_v53.py':
        for old, new in (
            ('warm-relay-c0-v53-', 'warm-relay-c0-v55-'),
            ('warm-v28.prepared-c0-v53', 'warm-v28.prepared-c0-v55'),
            ('warm-v28.saved-61224068', 'warm-v28.saved-61249308'),
            ('c0-continuation-v53.json', 'c0-continuation-v55.json'),
            ('c0-new-hold-v53.json', 'c0-completion-hold-v55.json'),
        ):
            source = once(source, old, new)
    elif name == 'continue_state_v53.py':
        source = once(source, 'from preflight_continue_v53 import accounting,RID',
            'from preflight_continue_v53 import accounting,RID\nfrom completion_policy import paused,guard')
        source = once(source,
            "        if original.read('status').get('state')!='EXPIRED' or original.read('control').get('stop_requested'):\n            raise ValueError('EXACT_FINISHED_WEBSITE_EXCHANGE_REQUIRED')",
            '        paused(c,original)')
        source = once(source, "idle_seconds=min(prior['idle_seconds'],900)", "idle_seconds=min(prior['idle_seconds'],300)")
        source = once(source, 'I_AUTHORIZE_NEW_7200_GPU_SECONDS', 'I_AUTHORIZE_TOTAL_C0_10622_GPU_SECONDS')
        source = once(source, '    with lock(c):\n        plan,_=prepared(c)', '    with lock(c):\n        guard(c)\n        plan,_=prepared(c)')
        source = once(source, '        plan,relay=prepared(c);held(c,plan);accounting(c.c)',
            '        plan,relay=prepared(c);guard(c);held(c,plan);accounting(c.c)')
        for old, new in (
            ('merit-c0-v53-', 'merit-c0-v55-'), ('61224068','61249308'),
            ('c0-new-hold-v53.json','c0-completion-hold-v55.json'),
            ('c0-binding-v53.json','c0-binding-v55.json'),
            ('warm-c0-continuation-v53','warm-c0-completion-v55'),
        ):
            source = source.replace(old,new)
        source = once(source, 'original_hold_unchanged=True,authorized_at=',
            'original_hold_unchanged=True,total_c0_cap_gpu_seconds=10622,prior_c0_gpu_seconds=3422,additional_gpu_seconds=3422,authorized_at=')
        source = once(source, 'SEPARATE_C0_HOLD_AUTHORIZED=7200',
            'C0_COMPLETION_AUTHORIZED=7200; PRIOR_C0_SPEND=3422; TOTAL_C0_CAP=10622; ADDITIONAL_AUTHORIZATION=3422')
    elif name == 'continue_launch_v53.py':
        source = once(source, "'evidence_api.py','parallel_review.py'}", "'evidence_api.py','parallel_review.py','completion_policy.py'}")
        source = once(source, 'from native_preflight_v53 import model_binding',
            'from native_preflight_v53 import model_binding\nfrom completion_policy import ObservedRelay,outcome')
        source = source.replace('c0-binding-v53.json','c0-binding-v55.json')
        source = once(source, 'c.S.monitor(process,relay,record_exit=record_exit,',
            'c.S.monitor(process,ObservedRelay(c,relay),record_exit=record_exit,')
        source = once(source, '        if code:raise SystemExit(code)',
            '        if code:raise SystemExit(code)\n        if not outcome(c):raise SystemExit(3)')
    elif name == 'continue_account_v53.py':
        source = once(source, '        if spent>7200:', '        from completion_policy import guard\n        guard(c)\n        if spent>7200:')
        source = once(source, "+'; CAP=7200; ORIGINAL_SPENT=14048; ORIGINAL_HOLD_UNCHANGED'",
            "+'; ATTEMPT_CAP=7200; PRIOR_C0_SPEND=3422; TOTAL_C0_CAP=10622; ORIGINAL_HOLD_UNCHANGED'")
        start = source.index('def finalize(c,primary):')
        source = source[:start] + 'def finalize(c,primary):\n    from completion_policy import settle\n    return settle(c,primary,reconcile)\n'
    elif name == 'preflight_continue_v53.py':
        source = once(source, "startswith('merit-warm-')", "startswith('merit-')")
    ast.parse(source)
    return source


def derive(repo, stage):
    from build_continue_v53 import checked
    from runtime_completion import publish, CPU_CHECK
    old = repo/'staging/c0-v53'
    raw = checked(old/'prepare_continue_v53.py','86f9f7c983020cedeb6fc53cf7d284e55fdad1dc9852eb22347d25f4c6f014b3')
    node = next(n for n in ast.parse(raw).body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='PINS' for t in n.targets))
    pins = ast.literal_eval(node.value)
    pins.update({'evidence_api.py':'9c48494ad9a9fffd398f837be64f9b8fd10d90d4f2cb75aaa86f54ffd35d6487',
        'parallel_review.py':'7816398b7f42d5a9ca31cb38a14b2a4dd18cc075d35e6085e382436790255677'})
    for name, pin in pins.items():
        source = transform(name,checked(old/name,pin).decode())
        if name == 'native_preflight_v53.py':
            tree = ast.parse(source)
            node = next(n for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='TOKEN_CHECK' for t in n.targets))
            lines = source.splitlines(keepends=True)
            start = sum(map(len,lines[:node.value.lineno-1]))+node.value.col_offset
            end = sum(map(len,lines[:node.value.end_lineno-1]))+node.value.end_col_offset
            source = source[:start]+repr(ast.literal_eval(node.value)+CPU_CHECK)+source[end:]
            source = once(source, "        if 'EXACT_COVERAGE_CONTEXT_CPU=PASS' not in result.stdout.splitlines():",
                "        if 'INSTALLED_PARSER_AND_REAL_TOKENIZER_CPU=PASS' not in result.stdout.splitlines():raise ValueError('PRIVATE_GLIMMER_FIX_CPU_CHECK_MISSING')\n        if 'EXACT_COVERAGE_CONTEXT_CPU=PASS' not in result.stdout.splitlines():")
        ast.parse(source)
        publish(stage/name,source.encode())
