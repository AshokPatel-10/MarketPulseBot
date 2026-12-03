from app.intelligence import calculate_market_breadth, classify_option_position, classic_pivot_levels, directional_outlook, summarize_option_positioning


def test_all_four_option_position_labels():
    assert classify_option_position("CE",2,120,100)["label"]=="LONG CALL BUILD-UP"
    assert classify_option_position("CE",-2,120,100)["label"].startswith("CALL WRITING")
    assert classify_option_position("CE",2,80,100)["label"]=="CALL SHORT-COVERING"
    assert classify_option_position("CE",-2,80,100)["label"]=="CALL LONG UNWINDING"
    assert classify_option_position("PE",2,120,100)["label"]=="LONG PUT BUILD-UP"
    assert classify_option_position("PE",-2,120,100)["label"].startswith("PUT WRITING")
    assert classify_option_position("PE",2,80,100)["label"]=="PUT SHORT-COVERING"
    assert classify_option_position("PE",-2,80,100)["label"]=="PUT LONG UNWINDING"


def test_missing_data_and_small_moves_are_not_mislabeled():
    missing=classify_option_position("PE",None,120,100)
    assert missing["confirmed"] is False and missing["direction_score"]==0
    assert classify_option_position("CE",2,120,None)["confirmed"] is False
    small=classify_option_position("CE",0.05,120,119.9)
    assert small["confirmed"] is True and small["direction_score"]==0
    assert small["label"].startswith("NO CLEAR")


def test_position_summary_breadth_and_pivot_outlook():
    positions=[classify_option_position("CE",2,120,100),classify_option_position("PE",-2,120,100)]
    summary=summarize_option_positioning(positions)
    assert summary["confirmed_contracts"]==2 and summary["label"]=="BULLISH POSITIONING"
    breadth=calculate_market_breadth([
        {"change_pct":1.0,"depth_imbalance_pct":20.0},
        {"change_pct":-1.0,"depth_imbalance_pct":-10.0},
        {"change_pct":0.0},
    ],expected_count=4)
    assert breadth["advancing"]==1 and breadth["declining"]==1 and breadth["unchanged"]==1
    assert breadth["coverage_pct"]==75.0 and breadth["advancers_pct"]==50.0
    levels=classic_pivot_levels({"high":110,"low":90,"last":105})
    assert round(levels["pivot"],2)==101.67
    outlook=directional_outlook(
        {"change_pct":1.0,"vwap_gap_pct":0.5,"high":110,"low":90,"last":105},
        {"advancers_pct":70,"avg_top5_depth_imbalance_pct":20},{"score":30})
    assert outlook["label"]=="BULLISH LEAN" and outlook["signals_available"]==5
    assert outlook["levels"]["r1"]>outlook["levels"]["pivot"]
