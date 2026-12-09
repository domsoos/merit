"""Glimmer-driven refinement: insufficient routes are normal research outcomes."""
from __future__ import annotations
import copy
from dataclasses import dataclass, field
import json
from pathlib import Path
import time


class RouteFailure(RuntimeError):
    pass


@dataclass
class Resolution:
    state: str
    rounds: int = 0
    selected: list = field(default_factory=list)
    candidates: list = field(default_factory=list)
    review: dict = field(default_factory=dict)
    reason: str = ''

    @property
    def accepted(self):
        return self.state == 'ACCEPTED'


def save(path, document):
    with Path(path).open('x') as handle:
        json.dump(document,handle,ensure_ascii=False,sort_keys=True,indent=2)
        handle.write('\n')


def queries(values):
    if not isinstance(values,list):
        return []
    result, seen = [], set()
    for value in values:
        if not isinstance(value,str) or not 1 <= len(value.strip()) <= 1000:
            continue
        value = value.strip()
        if value.casefold() not in seen:
            result.append(value)
            seen.add(value.casefold())
        if len(result) == 6:
            break
    return result


def topic_id(value):
    if type(value) is int and value > 0:
        return value
    if isinstance(value,str) and value.isascii() and value.isdecimal() and int(value) > 0:
        return int(value)
    raise RouteFailure('INVALID_CATALOG_TOPIC_ID')


def resolve_route(*, goal, plan, run_dir, retrieve, review, require_accepted,
                  deadline, progress=lambda **data: None, max_rounds=3):
    if not isinstance(goal,str) or not goal.strip() or not 1 <= max_rounds <= 3:
        raise RouteFailure('INVALID_ROUTE_REQUEST')
    original = copy.deepcopy(plan)
    current_queries = queries(original.get('topic_queries'))
    if not current_queries:
        return Resolution('NEEDS_CLARIFICATION',reason='NO_VALID_PLANNED_QUERIES')
    directory = Path(run_dir)/'route-iterations'
    directory.mkdir(mode=0o700)
    save(directory/'policy.json',{'max_rounds':max_rounds,'min_confidence':0.55,
                                 'goal':goal,'original_plan':original})
    seen, feedback = set(), {}
    last = Resolution('NEEDS_CLARIFICATION')
    for number in range(1,max_rounds+1):
        last.rounds = number
        if time.monotonic() >= deadline:
            last.state, last.reason = 'BUDGET_EXHAUSTED','ROUTE_TIME_BUDGET_REACHED'
            return last
        folder = directory/f'round-{number:02d}'
        folder.mkdir(mode=0o700)
        current = copy.deepcopy(original)
        current['topic_queries'] = list(current_queries)
        if feedback:
            current['route_feedback'] = feedback
        save(folder/'plan.json',current)
        progress(phase='REFINING_SEARCH' if number > 1 else 'SEMANTIC_TOPIC_SEARCH',round=number)
        try:
            raw = retrieve(goal=goal,plan=copy.deepcopy(current),queries=list(current_queries),run_dir=folder)
        except TimeoutError:
            last.state, last.reason = 'BUDGET_EXHAUSTED','ROUTE_TIME_BUDGET_REACHED'
            return last
        if not isinstance(raw,list):
            raise RouteFailure('INVALID_SEMANTIC_CANDIDATES')
        candidates, ids = [], set()
        for item in raw:
            identifier = topic_id(item.get('topic_id'))
            if identifier not in ids:
                candidates.append(copy.deepcopy(item))
                ids.add(identifier)
            if len(candidates) == 40:
                break
        save(folder/'candidates.json',candidates)
        if not candidates:
            return Resolution('NEEDS_CLARIFICATION',number,reason='NO_TOPIC_CANDIDATES')
        progress(phase='REVIEWING_TOPIC_ROUTE',round=number)
        try:
            assessment = review(goal=goal,plan=current,candidates=copy.deepcopy(candidates),
                                mode='home',seed=600+number)
        except json.JSONDecodeError:
            feedback = {'reason':'INVALID_JSON','instruction':'Return valid JSON matching the route-review schema.'}
            continue
        if time.monotonic() >= deadline:
            return Resolution('BUDGET_EXHAUSTED',number,candidates=candidates,reason='ROUTE_TIME_BUDGET_REACHED')
        if not isinstance(assessment,dict):
            feedback = {'reason':'INVALID_REVIEW_OBJECT'}
            continue
        save(folder/'review.json',assessment)
        last = Resolution('NEEDS_CLARIFICATION',number,candidates=candidates,review=assessment)
        try:
            selected = require_accepted(copy.deepcopy(assessment),min_confidence=0.55)
        except RuntimeError as exc:
            reason = str(exc)
            if not (reason == 'MESH_ROUTE_REVIEW_INSUFFICIENT'
                    or reason.startswith('MESH_ROUTE_REVIEW_LOW_CONFIDENCE=')
                    or reason == 'MESH_ROUTE_REVIEW_NO_SELECTION'):
                raise
            last.reason = reason
            save(folder/'decision.json',{'accepted':False,'reason':reason})
            seen.update(query.casefold() for query in current_queries)
            refined = [q for q in queries(assessment.get('refined_topic_queries')) if q.casefold() not in seen]
            if not refined:
                return last
            current_queries = refined
            feedback = {'reason':reason,'previous_review':assessment}
        else:
            try:
                valid = bool(selected) and all(topic_id(row.get('topic_id')) in ids for row in selected)
            except (RouteFailure,AttributeError):
                valid = False
            if not valid:
                last.reason = 'MODEL_SELECTED_UNKNOWN_TOPIC'
                feedback = {'reason':last.reason,'allowed_topic_ids':sorted(ids)}
                save(folder/'decision.json',{'accepted':False,'reason':last.reason})
                continue
            save(folder/'decision.json',{'accepted':True,'selected':selected})
            return Resolution('ACCEPTED',number,selected,candidates,assessment)
    last.reason = last.reason or 'REFINEMENT_LIMIT_REACHED'
    return last
