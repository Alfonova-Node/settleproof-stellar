"""settleproof — settlement verification for x402/MPP agent payments on Stellar."""
from .verify import verify_settlement, verify_batch, Verdict, Claim
from .soroban_verify import verify_soroban_settlement, decode_settlement_invocations
from .mpp_verify import verify_push_settlement, sign_credential, verify_source_signature, ReplayStore, SignedHashCredential

__all__ = ["verify_settlement", "verify_batch", "Verdict", "Claim",
           "verify_soroban_settlement", "decode_settlement_invocations",
           "verify_push_settlement", "sign_credential", "verify_source_signature",
           "ReplayStore", "SignedHashCredential"]
__version__ = "0.1.0"
