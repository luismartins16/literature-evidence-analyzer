"""Conceptual extraction catalog. Workbook fields are discovered and added dynamically."""
GROUPS = {
    'Study identification': 'title authors year venue doi study_design country objective',
    'Population': 'participants age population inclusion_criteria exclusion_criteria setting',
    'Fall risk': 'fra_objective problem temporal_scope risk_horizon risk_definition risk_representation risk_updating multifactoriality risk_domains domain_integration',
    'Sensors and data': 'sensor_types sensor_count sensor_placement imu_configuration sampling_frequency protocol dataset_size dataset_access ground_truth clinical_outcomes',
    'Computation': 'preprocessing features biomechanical_metrics algorithms architectures statistical_models temporal_model fusion implementation personalisation',
    'Validation': 'validation split cross_validation subject_independence external_validation performance_metrics uncertainty clinical_reference author_limitations methodological_concerns',
    'Explainability': 'interpretability xai feature_importance clinical_interpretability explanation_limitations',
    'Translation': 'clinical_use deployment real_world_validation future_work',
    'Review classification': 'validation_level explainability_level clinical_translation_level clinical_relevance deployment_readiness multifactoriality_level eligibility research_questions',
}
CATALOG = {f: f.replace('_', ' ').capitalize() for words in GROUPS.values() for f in words.split()}
CATALOG['performance_metrics'] = 'Exact metrics, units, model, population, task, evaluation setup and uncertainty. Keep each experiment separately labeled.'
CATALOG['methodological_concerns'] = 'System-identified concerns, always interpretation; distinguish from author-reported limitations.'

# Exact aliases are suggestions, never inferred workbook columns.
ALIASES = {
    'article title': 'title', 'journal / venue': 'venue', 'study type': 'study_design',
    'target population': 'population', 'sample size': 'participants', 'data collection setting': 'setting',
    'temporal scope': 'temporal_scope', 'risk horizon': 'risk_horizon', 'wearable sensor types': 'sensor_types',
    'sensor placement': 'sensor_placement', 'wearable-derived features': 'features', 'fusion strategy': 'fusion',
    'model type': 'algorithms', 'temporal modeling': 'temporal_model', 'validation protocol': 'validation',
    'subject independence': 'subject_independence', 'external validation': 'external_validation',
    'performance metrics': 'performance_metrics', 'xai methods used': 'xai', 'intended clinical use': 'clinical_use',
    'deployment context': 'deployment', 'authors acknowledge limitations': 'author_limitations',
    'validation level': 'validation_level', 'explainability level': 'explainability_level',
}
