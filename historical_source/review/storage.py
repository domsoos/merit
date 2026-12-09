"""Private, versioned pilot-review storage. No compute or credential operations."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3

PROBLEMS={
'q1_nte':'Negative thermal expansion',
'q2_perovskite':'Stiff perovskites',
'q3_oxide_low_kl':'Low-conductivity oxides',
'q4_soft_high_kl':'Soft, high-conductivity materials',
'q5_lfp_barrier':'Directional LiFePO4 migration barriers'}
METRICS=('relevance','mechanistic_specificity','plausibility','falsifiability')
VERSION='naacl-demo-v1'

def encoded(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)

def answers(value,final=False):
    if not isinstance(value,dict) or set(value)!={'ratings','cannot_assess','comment'}:
        raise ValueError('INVALID_REVIEW_FIELDS')
    ratings,reasons,comment=value['ratings'],value['cannot_assess'],value['comment']
    if not isinstance(ratings,dict) or set(ratings)!=set(METRICS) or not isinstance(reasons,dict):
        raise ValueError('FOUR_RATINGS_REQUIRED')
    if not set(reasons).issubset(METRICS) or any(not isinstance(v,str) or len(v)>300 for v in reasons.values()):
        raise ValueError('INVALID_CANNOT_ASSESS_REASON')
    for key,v in ratings.items():
        if v is not None and (type(v) is not int or not 1<=v<=5):raise ValueError('INVALID_SCORE')
        if final and v is None and not reasons.get(key,'').strip():raise ValueError('EXPLAIN_CANNOT_ASSESS')
        if v is not None and reasons.get(key,'').strip():raise ValueError('SCORE_AND_ABSTENTION_CONFLICT')
    if not isinstance(comment,str) or len(comment)>1500:raise ValueError('COMMENT_TOO_LONG')
    return value

from .publication import Publishing

class Store(Publishing):
    def __init__(self,path):
        path=Path(path)
        if path.is_symlink() or path.parent.is_symlink():raise ValueError('STORAGE_SYMLINK_REFUSED')
        if path.exists() and (path.stat().st_uid!=os.geteuid() or path.stat().st_mode&0o077):
            raise ValueError('PRIVATE_STORAGE_REQUIRED')
        path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        # Create with owner-only permissions before SQLite opens it.
        fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600);os.close(fd)
        self.db=sqlite3.connect(path,isolation_level=None,timeout=10)
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS reviewers(id TEXT PRIMARY KEY,consent TEXT NOT NULL,
          expertise TEXT NOT NULL,approved INTEGER NOT NULL,at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS cases(problem TEXT PRIMARY KEY,identity TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS items(id TEXT PRIMARY KEY,problem TEXT NOT NULL,
          condition TEXT NOT NULL,artifact TEXT NOT NULL,display_sha TEXT NOT NULL,
          output TEXT NOT NULL,rubric TEXT NOT NULL,UNIQUE(problem,condition));
        CREATE TABLE IF NOT EXISTS claims(id TEXT PRIMARY KEY,item TEXT NOT NULL REFERENCES items(id),
          reviewer TEXT NOT NULL REFERENCES reviewers(id),request TEXT NOT NULL,
          until REAL NOT NULL,state TEXT NOT NULL,draft TEXT,payload TEXT,payload_sha TEXT,
          submitted_at REAL,UNIQUE(reviewer,request));
        CREATE UNIQUE INDEX IF NOT EXISTS one_live_review ON claims(reviewer,item)
          WHERE state IN ('active','submitted');
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,reviewer TEXT NOT NULL,
          claim TEXT,event TEXT NOT NULL,at REAL NOT NULL);
        ''')
    def close(self):self.db.close()
    def enroll(self,user,consent,expertise,approved,now):
        if consent!=VERSION or not expertise or len(expertise)!=len(set(expertise)) or not set(expertise).issubset(PROBLEMS):
            raise ValueError('CONSENT_AND_EXPERTISE_REQUIRED')
        self.db.execute('''INSERT INTO reviewers VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
            consent=excluded.consent,expertise=excluded.expertise,
            approved=MAX(reviewers.approved,excluded.approved)''',
            (user,consent,encoded(expertise),int(approved),now))
    def reviewer(self,user):
        row=self.db.execute('SELECT consent,expertise,approved FROM reviewers WHERE id=?',(user,)).fetchone()
        return None if row is None else dict(consent_version=row[0],expertise=json.loads(row[1]),approved=bool(row[2]))
