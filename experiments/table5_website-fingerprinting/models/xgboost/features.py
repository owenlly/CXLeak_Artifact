"""The original sixteen XGBoost features, computed from a complete latency trace."""
import numpy as np
from scipy.stats import skew, kurtosis

FEATURES = ['mean', 'maximum', 'minimum', 'std', 'variance', 'range', 'sum',
            'count_above_mean', 'count_below_mean', 'percentile_25', 'percentile_75',
            'interquartile_range', 'skewness', 'kurtosis', 'mean_crossings',
            'maximum_deviation_from_mean']


def extract_features(lat):
    lat = np.asarray(lat)
    mean = np.mean(lat)
    p25, p75 = np.percentile(lat, 25), np.percentile(lat, 75)
    return np.asarray([
        mean, np.max(lat), np.min(lat), np.std(lat), np.var(lat),
        np.max(lat) - np.min(lat), np.sum(lat), np.sum(lat > mean), np.sum(lat < mean),
        p25, p75, p75 - p25, skew(lat), kurtosis(lat),
        np.sum(np.diff(np.sign(lat - mean)) != 0), np.max(np.abs(lat - mean)),
    ], dtype=np.float64)
