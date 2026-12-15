import pytest
import time
from app.db import Session, Job
from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)

def test_missing_glb_prevents_completion():
    """Regression test proving that a completed status requires physical artifacts."""
    with Session() as s:
        # Create a mock job
        j = Job(id='test-fail-native', status='completed', project_id='default', name='Mock Job')
        s.add(j)
        s.commit()
    
    # Query API, this should downgrade it to failed because GLB is missing
    r = client.get('/api/jobs/test-fail-native')
    assert r.status_code == 200
    assert r.json()['status'] == 'failed'
    assert 'missing' in r.json()['message']

def test_stale_heartbeat_fails_job():
    """Regression test proving that stale heartbeats downgrade running jobs."""
    with Session() as s:
        j = Job(id='test-stale-hb', status='running', project_id='default', name='Stale Job', updated=time.time() - 100)
        s.add(j)
        s.commit()
    
    r = client.get('/api/jobs/test-stale-hb')
    assert r.status_code == 200
    assert r.json()['status'] == 'failed'
    assert 'stale' in r.json()['message']
