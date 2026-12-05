"""
Test script to verify the passing accuracy metric fix.
This test ensures accuracy decreases when collisions occur.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from simulation.fourway_intersection import FourWayIntersection
from simulation.fourway_traffic_manager import FourWayTrafficManager

def test_passing_accuracy_with_collisions():
    """
    Test that passing accuracy correctly reflects collision rate.
    """
    print("="  * 60)
    print("Testing Passing Accuracy Metric")
    print("=" * 60)
    
    intersection = FourWayIntersection(center_x=250.0, center_y=250.0, size=40.0)
    manager = FourWayTrafficManager(intersection, road_length=500.0)
    
    # Scenario: Simulate metrics
    assert manager.get_safety_stats()["safety_accuracy_pct"] is None
    # One pair collision can fail two vehicles. Each vehicle contributes one outcome.
    intersection.total_safe_crossings = 8
    manager.total_collisions = 1
    manager.failed_crossings = 2
    stats = manager.get_safety_stats()
    assert stats["total_collisions"] == 1
    assert stats["total_failed_crossings"] == 2
    assert stats["total_crossing_attempts"] == 10
    assert stats["safety_accuracy_pct"] == 80.0


def test_hysteresis():
    """
    Test that state transition hysteresis works correctly.
    """
    print("\n" + "=" * 60)
    print("Testing State Transition Hysteresis")
    print("=" * 60)
    
    from simulation.vehicle import VehicleAgent, AgentState
    from simulation.direction import Route
    
    route = Route("north", "south")
    agent = VehicleAgent(vehicle_id=1, route=route, position=280.0)
    
    print("\n1. Vehicle approaching intersection (speed=10 m/s)")
    agent.current_speed = 10.0
    agent.update_agent_state(250.0, 250.0, 40.0, False, 0.1)
    print(f"   State: {agent.agent_state.value}")
    assert agent.agent_state == AgentState.NEGOTIATING, "Should be NEGOTIATING"
    print("   ✓ Correct")
    
    print("\n2. Vehicle slows to 0.5 m/s (at old threshold)")
    agent.current_speed = 0.5
    agent.update_agent_state(250.0, 250.0, 40.0, False, 0.1)
    print(f"   State: {agent.agent_state.value}")
    print(f"   (Old behavior would transition to WAITING)")
    assert agent.agent_state == AgentState.NEGOTIATING, "Should stay NEGOTIATING due to hysteresis"
    print("   ✓ Correct: Stays NEGOTIATING (hysteresis working)")
    
    print("\n3. Vehicle slows to 0.2 m/s (below WAITING threshold)")
    agent.current_speed = 0.2
    agent.update_agent_state(250.0, 250.0, 40.0, False, 0.1)
    print(f"   State: {agent.agent_state.value}")
    assert agent.agent_state == AgentState.WAITING, "Should enter WAITING"
    print("   ✓ Correct: Enters WAITING")
    
    print("\n4. Vehicle speeds up to 0.5 m/s (at old threshold)")
    agent.current_speed = 0.5
    agent.update_agent_state(250.0, 250.0, 40.0, False, 0.1)
    print(f"   State: {agent.agent_state.value}")
    print(f"   (Old behavior would transition to NEGOTIATING)")
    assert agent.agent_state == AgentState.WAITING, "Should stay WAITING due to hysteresis"
    print("   ✓ Correct: Stays WAITING (hysteresis working)")
    
    print("\n5. Vehicle speeds up to 0.8 m/s (above MOVING threshold)")
    agent.current_speed = 0.8
    agent.update_agent_state(250.0, 250.0, 40.0, False, 0.1)
    print(f"   State: {agent.agent_state.value}")
    assert agent.agent_state == AgentState.NEGOTIATING, "Should exit WAITING"
    print("   ✓ Correct: Exits WAITING")
    
    print("\n" + "=" * 60)
    print("✅ HYSTERESIS TESTS PASSED!")
    print("=" * 60)
    print("\nHysteresis Summary:")
    print("  Enter WAITING: speed < 0.3 m/s")
    print("  Exit WAITING:  speed > 0.7 m/s")
    print("  Dead zone: 0.3 - 0.7 m/s prevents oscillation")

def main():
    try:
        test_passing_accuracy_with_collisions()
        test_hysteresis()
        
        print("\n" + "=" * 60)
        print("✅ ALL STABILIZATION TESTS PASSED!")
        print("=" * 60)
        print("\nPhase 1 is now stabilized and ready for Phase 2!")
        
    except AssertionError as e:
        print(f"\n❌ TEST FAILED: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ ERROR: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

if __name__ == "__main__":
    main()
