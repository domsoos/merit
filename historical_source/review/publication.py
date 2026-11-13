"""Offline import boundary. Only completed scientific runs should reach publish."""
import hashlib
from urllib.parse import urlsplit

class Publishing:
    def publish(self,item,problem,condition,raw,output,expected_sha,case_identity):
        # This checks artifact/pair bindings. It does not self-certify science.
        # There is intentionally no HTTP publication endpoint.
        from .storage import PROBLEMS,VERSION,encoded
        if problem not in PROBLEMS or condition not in {'C0','C1','C2','C3','C4'} or not item:
            raise ValueError('INVALID_STUDY_ITEM')
        keys={'question_sha256','evidence_sha256','initial_sha256','protocol_sha256','model_revision'}
        if not isinstance(case_identity,dict) or set(case_identity)!=keys:raise ValueError('CASE_BINDING_REQUIRED')
        for key,value in case_identity.items():
            if not isinstance(value,str) or not value:raise ValueError('INVALID_CASE_IDENTITY')
            if key!='model_revision':
                if len(value)!=64:raise ValueError('INVALID_CASE_HASH')
                int(value,16)
        if hashlib.sha256(raw).hexdigest()!=expected_sha:raise ValueError('ARTIFACT_HASH_MISMATCH')
        if set(output)!={'research_question','hypothesis','sources'} or not isinstance(output['sources'],list):
            raise ValueError('INVALID_DISPLAY_DOCUMENT')
        for key in ('research_question','hypothesis'):
            if not isinstance(output[key],str) or not output[key].strip():raise ValueError('EMPTY_SCIENTIFIC_TEXT')
        if hashlib.sha256(output['research_question'].encode()).hexdigest()!=case_identity['question_sha256']:
            raise ValueError('SCIENTIFIC_QUESTION_CHANGED')
        for source in output['sources']:
            if set(source)!={'title','url','excerpt','evidence_level'} or any(not isinstance(v,str) for v in source.values()):
                raise ValueError('INVALID_SOURCE_CARD')
            if source['evidence_level'] not in {'title_only','abstract','full_text'}:raise ValueError('INVALID_EVIDENCE_LEVEL')
            if source['url']:
                parsed=urlsplit(source['url'])
                if parsed.scheme not in {'http','https'} or not parsed.hostname or parsed.username or parsed.password:
                    raise ValueError('INVALID_SOURCE_URL')
        text=encoded(output);display_sha=hashlib.sha256(text.encode()).hexdigest()
        record=(item,problem,condition,expected_sha,display_sha,text,VERSION)
        self.db.execute('BEGIN IMMEDIATE')
        try:
            identity=encoded(case_identity)
            case=self.db.execute('SELECT identity FROM cases WHERE problem=?',(problem,)).fetchone()
            if case and case[0]!=identity:raise ValueError('PAIRED_CASE_INPUTS_CHANGED')
            if not case:self.db.execute('INSERT INTO cases VALUES (?,?)',(problem,identity))
            old=self.db.execute('SELECT * FROM items WHERE id=?',(item,)).fetchone()
            if old:
                if old!=record:raise ValueError('IMMUTABLE_ITEM_CHANGED')
            else:self.db.execute('INSERT INTO items VALUES (?,?,?,?,?,?,?)',record)
            self.db.execute('COMMIT')
        except BaseException:self.db.execute('ROLLBACK');raise
