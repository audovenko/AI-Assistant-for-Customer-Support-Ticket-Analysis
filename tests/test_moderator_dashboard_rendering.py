from __future__ import annotations

from moderator_client.rendering import render_dashboard


def test_render_dashboard_includes_route_feedback_charts():
    stats = {
        "generated_at": "2026-05-12T12:00:00+00:00",
        "window_days": 30,
        "total_tickets": 4,
        "active_tickets": 3,
        "closed_tickets": 1,
        "tickets_with_triage": 4,
        "triage_coverage": 1.0,
        "avg_confidence": 0.73,
        "needs_review_count": 1,
        "needs_review_rate": 0.25,
        "manual_feedback_total": 3,
        "feedback_comparison_total": 3,
        "accepted_routes": 2,
        "rerouted_routes": 1,
        "feedback_accuracy": 2 / 3,
        "current_route_comparison_total": 3,
        "current_route_match_rate": 2 / 3,
        "tickets_by_status": {"new": 1, "closed": 1},
        "triage_state_counts": {"ready": 2, "pending": 1},
        "triage_jobs_by_status": {"completed": 2},
        "email_deliveries_by_status": {"sent": 1},
        "departments": [
            {
                "dept_id": "D01",
                "name": "Аккаунт",
                "predicted_count": 2,
                "final_count": 2,
                "feedback_total": 2,
                "accepted_count": 2,
                "rerouted_count": 0,
            },
            {
                "dept_id": "D02",
                "name": "Биллинг",
                "predicted_count": 1,
                "final_count": 1,
                "feedback_total": 1,
                "accepted_count": 0,
                "rerouted_count": 1,
            },
        ],
    }

    _, charts, departments, *_ = render_dashboard(stats)

    assert "Совпадение AI и финального маршрута" in charts
    assert "Маршрут подтверждён" in charts
    assert "Маршрут изменён" in charts
    assert "66.7%" in charts
    assert "Triage jobs" in charts
    assert "Email-доставки" in charts
    assert "dashboard-bar-head" in charts
    assert departments[0][0].startswith("D01")
