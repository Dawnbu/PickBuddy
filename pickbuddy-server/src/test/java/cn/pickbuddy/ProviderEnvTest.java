package cn.pickbuddy;

import static org.junit.jupiter.api.Assertions.*;

import org.junit.jupiter.api.Test;

class ProviderEnvTest {
  @Test
  void onlyProviderData() {
    ProviderEnv.validate("# example\nMODEL_ID=a\nNEW_API_KEY=a=b$c#d\nJD_TOKEN=\n");
    for (var value : new String[]{"PB_DB=a", "PROFILE_MASTER_KEY=x", "LD_PRELOAD=x", "NEW_KEY=a\nNEW_KEY=b",
        "PB_INTERNAL_TOKEN=y", "no key", "A_TOKEN= x", "A_TOKEN=a\rB_TOKEN=b"}) {
      assertThrows(Problem.class, () -> ProviderEnv.validate(value));
    }
  }
}
