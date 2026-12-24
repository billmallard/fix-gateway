import pytest
import importlib
import fixgw.quorum as quorum
import fixgw.database as fixdatabase
from fixgw import autopilot
from fixgw.plugins.stratux import traffic
from tests.waiting import wait_until


# The one-source claims (FGC1, and the traffic block's, TFCNET2) are
# process-wide, and a test opens sources it never closes: each test starts
# with none held.
@pytest.fixture(autouse=True)
def no_source_claims():
    autopilot.release_all()
    traffic.release_all()
    yield
    autopilot.release_all()
    traffic.release_all()


# Use this fixture in any test that needs fixgw.database
# It will provide a frshly init database for each test
@pytest.fixture
def database():
    importlib.reload(fixdatabase)
    importlib.reload(quorum) # as quorum
    # Set Quorum so it is usable if a test wants to
    # test quorum related features
    quorum.nodeid = 1
    quorum.vote_key = f"QVOTE{quorum.nodeid}"

    fixdatabase.init("src/fixgw/config/database.yaml")
    # Ensure the DB is fully loaded to avoid random 
    # dictionary changed size during iteration
    # errors

    def loaded():
        try:
            return fixdatabase.get_raw_item("ZZLOADER") is not None
        except Exception:
            return False

    wait_until(loaded, message="ZZLOADER in the database")
    return fixdatabase
    
