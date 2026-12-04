"""Read-only first-two distinct-reviewer cohort; retain all submissions in SQLite."""
import csv, os, sqlite3
from pathlib import Path

PRIMARY_SQL="""
WITH people AS (
 SELECT id,item,reviewer,submitted_at,payload_sha,
 ROW_NUMBER() OVER(PARTITION BY item,reviewer ORDER BY submitted_at,id) AS person_rank
 FROM claims WHERE state='submitted'
), ranked AS (
 SELECT id,item,reviewer,submitted_at,payload_sha,
 ROW_NUMBER() OVER(PARTITION BY item ORDER BY submitted_at,id) AS primary_rank
 FROM people WHERE person_rank=1
)
SELECT id,item,reviewer,submitted_at,payload_sha,primary_rank
FROM ranked WHERE primary_rank<=2 ORDER BY item,primary_rank
"""

def select(db):
    if db.execute("SELECT COUNT(*) FROM claims WHERE state='submitted' AND submitted_at IS NULL").fetchone()[0]:
        raise ValueError('MISSING_SUBMISSION_TIME; DO_NOT_GUESS_COHORT_ORDER')
    return db.execute(PRIMARY_SQL).fetchall()

if __name__=='__main__':
    os.umask(0o077)
    path=Path('/global/cfs/cdirs/m5216/merit-gateway/runs/review-v54/study.sqlite')
    db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=30)
    try:
        db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
        rows=select(db)
        total=db.execute("SELECT COUNT(*) FROM claims WHERE state='submitted'").fetchone()[0]
    finally:db.close()
    output=Path(__file__).with_name('primary_review_selection.csv')
    with output.open('w',newline='') as file:
        writer=csv.writer(file);writer.writerow(['claim_id','item_id','reviewer_id','submitted_at','payload_sha256','primary_rank']);writer.writerows(rows)
    print('ALL_SUBMISSIONS_RETAINED:',total,'PRIMARY_SELECTED:',len(rows),'SELECTION:',output)
