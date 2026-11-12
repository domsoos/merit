"""Website worker handoff after real grounding and all four native outputs."""
import json
from pathlib import Path
import time
from contracts import DESCRIPTIONS
from community_engine import run_community
from community_model import LocalModel
from grounding_handoff import evidence_summary, session_assessment
from science_recovery_v37 import ScienceSession as RecoverySession, report_service_failure
from science_session_legacy_v29 import ScienceFailure, read_json, run_command, stop_process


class ScienceSession(RecoverySession):
    def run(self):
        self.community_waiting = False
        self.community_retry_exhausted = False
        self.community_repairs = 3
        super().run()
        if self.waiting or not hasattr(self, 'pack'):
            return
        record = read_json(self.exchange.path.parent / 'workspace-request.json')
        self.level = record['request']['community_level']
        if self.level not in DESCRIPTIONS:
            raise ScienceFailure('INVALID_COMMUNITY_LEVEL')
        if len(self.hypotheses) != 4:
            self.publish('NATIVE_INCOMPLETE', community_executed=False,
                         user_message='Some co-scientists did not finish. The literature and available proposals are saved; you can discuss them here.')
            return
        self.complete_community()

    def complete_community(self):
        model = self.environment['MERIT_SERVED_MODEL']
        revision = self.environment.get('MERIT_MODEL_REVISION')
        initial = {item['alias']: {'hypothesis': item['text']} for item in self.hypotheses}
        def progress(**fields):
            self.exchange.update_status(state='GROUNDING')
            self.publish('COMMUNITY_RUNNING', community_level=self.level, community_progress=fields)
        result = run_community(level=self.level, goal=self.pack['claim'], initial=initial,
            evidence_pack=self.pack, invoke=LocalModel(self.environment['MERIT_OPENAI_BASE_URL'], self.exchange.api_key()),
            output=self.scratch / 'community', model=model, model_revision=revision, backend='live',
            deadline=self.deadline - 120, stopped=self.stopped, token_count=self.token_count,
            context_limit=self.context_limit, progress=progress, repair_limit=self.community_repairs)
        self.community_result = result
        self.community_retry_exhausted = result['status'] == 'NEEDS_RETRY' and self.community_repairs >= 6
        self.state.pop('user_message', None)
        self.state.pop('next_action', None)
        if result['status'] == 'COMPLETED':
            self.community_waiting = False
            self.publish('DIALOGUE_READY', community_level=self.level, community_executed=True,
                         community_result=result['result'], novelty_assessment_status='PENDING_INDEPENDENT_SEARCH',
                         community_accounting=result['accounting'], physical_properties_validated=False)
        else:
            self.community_waiting = result['status'] == 'NEEDS_RETRY' and not self.community_retry_exhausted
            phase = 'COMMUNITY_RETRY_LIMIT' if self.community_retry_exhausted else result['status']
            message = ('The Community repair limit was reached. Your evidence and completed contributions '
                       'are saved. You can continue discussing the saved evidence here.'
                       if self.community_retry_exhausted else
                       'The Community stage paused. Your evidence and completed contributions are saved. '
                       + ('Type retry to continue within this allocation.' if self.community_waiting
                          else 'You can continue discussing the saved evidence here.'))
            self.publish(phase,
                community_executed=False, community_level=self.level, community_accounting=result.get('accounting'),
                user_message=message)

    def pause_result(self, result, question):
        super().pause_result(result, question)
        pack = result.get('evidence_pack') or {}
        assessment = session_assessment(result)
        if pack.get('claim') == question:
            self.publish(self.state['state'], papers=evidence_summary(pack),
                         coverage_assessment=assessment, literature_leads=pack.get('literature_leads', []))
        clarifications = assessment.get('clarification_questions') or []
        if clarifications:
            self.notice = 'Please clarify: ' + ' '.join(clarifications) + ' Your original request and evidence are saved.'
            self.publish('NEEDS_CLARIFICATION', user_message=self.notice)

    def handle_turn(self, turn):
        retry = turn['text'].strip().casefold() == 'retry'
        if getattr(self, 'community_retry_exhausted', False) and retry:
            self.exchange.finish_turn(turn, state='ANSWERED', answer=self.state['user_message'])
            self.exchange.update_status(state='READY', active_sequence=None)
            return True
        if not self.community_waiting:
            return super().handle_turn(turn)
        if turn['sequence'] != 1 and not retry:
            return super().handle_turn(turn)
        if turn['sequence'] != 1 and retry and self.community_repairs == 3:
            self.community_repairs = 6
            self.complete_community()
            if self.community_result['status'] == 'COMPLETED':
                return False
        self.exchange.finish_turn(turn, state='ANSWERED', answer=self.state['user_message'])
        self.exchange.update_status(state='READY', active_sequence=None)
        return True

    def messages(self, turn, token_count, limit):
        result = getattr(self, 'community_result', {})
        if result.get('status') != 'COMPLETED':
            return super().messages(turn, token_count, limit)
        extra = ('\nRECORDED_COMMUNITY_PROTOCOL=' + self.level
                 + '\nCommunity coordination used Glimmer role contexts after four native framework runs. '
                   'Its execution is recorded, but scientific support and novelty remain unverified. '
                 + '\nCOMMUNITY_HYPOTHESIS=' + json.dumps(result['result'], ensure_ascii=False))
        def include_community(messages):
            enriched = [dict(message) for message in messages]
            enriched[0]['content'] = enriched[0]['content'].replace(
                'that the Community C0-C4 protocol executed.', 'that properties or novelty were validated.')
            enriched[0]['content'] += extra
            return enriched
        # Let the existing owner-scoped transcript logic trim history using the
        # complete system context, including the final Community contribution.
        messages = super().messages(turn, lambda values: token_count(include_community(values)), limit)
        return include_community(messages)
