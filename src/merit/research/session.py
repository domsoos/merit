"""Canonical scientific session integration."""

from merit.community.protocols import LocalModel
from merit.research.execution import execute_session_community


class ScientificSessionMixin:
    def complete_community(self):
        model = self.environment['MERIT_SERVED_MODEL']
        revision = self.environment.get('MERIT_MODEL_REVISION')
        initial = {item['alias']: {'hypothesis': item['text']} for item in self.hypotheses}
        def progress(**fields):
            self.exchange.update_status(state='GROUNDING')
            self.publish('COMMUNITY_RUNNING', community_level=self.level, community_progress=fields)
        result = execute_session_community(self, level=self.level, goal=self.pack['claim'], initial=initial,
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
