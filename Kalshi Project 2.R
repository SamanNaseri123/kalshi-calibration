library(dplyr)
library(readr)
library(purrr)
library(stringr)
library(tidyr)
library(lubridate)
library(ggplot2)
library(gt)

# ---- USER SETTINGS ----

input_dir  <- "/Users/htopo/school stuff/Economics/"

time_col    <- "end_period_ts"          # unix or ISO datetime
price_col   <- "price_mean_dollars" # 0–1 or 0–100 scaling
outcome_col <- "outcome"            # final result (0/1)

upper_thresh <- 0.965   # 98.5 cents
lower_thresh <- 0.035   # 1.5 cents
window_hours <- 168      # must stay extreme for this long

# ---- Helpers ----

parse_time_col <- function(x) {
  as_datetime(x, tz = "UTC")
}

find_effective_end_brier <- function(time,
                                     price,
                                     outcome,
                                     brier_threshold = 0.035^2,  # ~ |p - y| <= 0.015
                                     window_hours   = 48,
                                     min_points     = 2) {
  # outcome should be 0 or 1, usually constant over the series
  if (length(unique(outcome[!is.na(outcome)])) > 1) {
    warning("Outcome has multiple values; using the first non-NA.")
  }
  y <- outcome[which(!is.na(outcome))[1]]
  if (is.na(y) || !(y %in% c(0, 1))) {
    # If outcome is unknown, just return the last time
    return(max(time, na.rm = TRUE))
  }
  
  # Align and clean -------------------------------------------------
  if (length(time) != length(price)) {
    stop("time and price must have the same length")
  }
  
  keep <- is.finite(time)  & !is.na(time) &
    is.finite(price) & !is.na(price)
  if (!any(keep)) {
    return(max(time, na.rm = TRUE))
  }
  
  time  <- time[keep]
  price <- price[keep]
  
  # Sort by time ascending
  ord   <- order(time)
  time  <- time[ord]
  price <- price[ord]
  
  # Brier scores
  brier  <- (price - y)^2
  stable <- brier <= brier_threshold & !is.na(brier)
  
  n <- length(time)
  if (!any(stable)) {
    # No stable points at all
    return(time[n])
  }
  
  # Convert to numeric seconds if POSIXct
  if (inherits(time, "POSIXt")) {
    t_numeric   <- as.numeric(time)
    window_secs <- window_hours * 3600
  } else {
    t_numeric   <- as.numeric(time)
    window_secs <- window_hours * 3600
  }
  
  # Find the maximal stable suffix: indices s..n such that
  # stable[i] == TRUE for i >= s, and (s == 1 or stable[s-1] == FALSE)
  i <- n
  while (i >= 1 && stable[i]) {
    i <- i - 1
  }
  # After the loop:
  #   i is index of last NON-stable point before the suffix (or 0 if all stable)
  s <- i + 1
  
  # Check if we actually have a stable suffix
  if (s > n) {
    # last point is non-stable; no stable suffix
    return(time[n])
  }
  
  # Duration and size of the stable suffix
  t_start <- t_numeric[s]
  t_end   <- t_numeric[n]
  duration_secs <- t_end - t_start
  n_suffix      <- n - s + 1
  
  # Require at least window_hours and min_points
  if (duration_secs >= window_secs && n_suffix >= min_points) {
    # Cutoff at the *start* of the stable suffix
    if (inherits(time, "POSIXt")) {
      return(time[s])
    } else {
      return(t_numeric[s])
    }
  } else {
    # Stable region too short / too few points → no early effective end
    return(time[n])
  }
}


process_market_file <- function(file_path,
                                volume_threshold = 10000,      # NEW
                                brier_thresh = (0.035)^2,  # for effective resolution
                                window_hours = 48) {
  
  message("Processing: ", file_path)
  
  df_raw <- readr::read_csv(file_path, show_col_types = FALSE)
  
  needed <- c(time_col, price_col, outcome_col, "volume")
  if (!all(needed %in% names(df_raw))) {
    warning("Missing required columns in ", file_path, "; skipping.")
    return(tibble())
  }
  
  df <- df_raw %>%
    mutate(
      .time_raw    = .data[[time_col]],
      .price_raw   = readr::parse_double(as.character(.data[[price_col]]),
                                         na = c("", "NA", "NaN")),
      .outcome_raw = .data[[outcome_col]],
      .volume_raw  = readr::parse_double(as.character(volume)),
      time         = parse_time_col(.time_raw)
    ) %>%
    arrange(time)
  
  # -------------------------------
  # Drop leading NA prices
  # -------------------------------
  first_valid_idx <- which(!is.na(df$.price_raw))[1]
  if (is.na(first_valid_idx)) {
    warning("All prices NA in ", file_path, "; skipping.")
    return(tibble())
  }
  
  df <- df %>%
    slice(first_valid_idx:n()) %>%
    tidyr::fill(.price_raw, .direction = "down") %>%
    filter(!is.na(.price_raw))
  
  if (nrow(df) == 0) {
    warning("No usable price data in ", file_path)
    return(tibble())
  }
  
  # -------------------------------
  # Normalize price to [0,1]
  # -------------------------------
  price_vec <- df$.price_raw
  if (max(price_vec, na.rm = TRUE) > 1.0001) {
    price_vec <- price_vec / 100
  }
  
  df <- df %>% mutate(price = price_vec)
  
  # -------------------------------
  # Extract outcome
  # -------------------------------
  outcome_vals <- unique(df$.outcome_raw[!is.na(df$.outcome_raw)])
  if (length(outcome_vals) != 1) {
    warning("Outcome not constant in ", file_path, "; skipping.")
    return(tibble())
  }
  outcome <- outcome_vals[1]
  
  # -------------------------------
  # NEW: volume threshold filtering
  # -------------------------------
  total_volume <- sum(df$.volume_raw, na.rm = TRUE)
  
  if (total_volume < volume_threshold) {
    message("Skipping ", file_path,
            " due to low total volume: ", total_volume)
    return(tibble())
  }
  
  # -------------------------------
  # Effective resolution (Brier-based)
  # -------------------------------
  eff_res_time <- find_effective_resolution_by_brier(
    time_vec   = df$time,
    price_vec  = df$price,
    outcome    = outcome,
    brier_thresh = brier_thresh,
    window_h = window_hours
  )
  
  # -------------------------------
  # Truncate + compute brier & rel time
  # -------------------------------
  df_trunc <- df %>%
    filter(time <= eff_res_time) %>%
    mutate(
      market_id        = tools::file_path_sans_ext(basename(file_path)),
      outcome          = outcome,
      brier            = (price - outcome)^2,
      rel_hours_to_end = as.numeric(difftime(time, eff_res_time, units = "hours")),
      rel_days_to_end  = as.numeric(difftime(time, eff_res_time, units = "days")),
      volume           = .volume_raw
    )
  
  return(df_trunc)
}

plot_brier <- function(name){
  ggplot(name, aes(x = rel_hours_to_end, y = brier, group = market_id)) +
    geom_line(alpha = 0.2) +
    labs(
      x = "Hours to effective end (0 = effective resolution)",
      y = "Brier score",
      title = "Brier score trajectories (hourly) normalized by effective end"
    ) +
    theme_minimal()
}

generate_summary <- function(name){
  files <- list.files(paste0(input_dir,name), pattern = "\\.csv$", full.names = TRUE)
  name <- purrr::map_dfr(files, process_market_file)
  plot_brier(name)
}


summarise_by_market_timebins <- function(df,
                                         market_col   = "market_id",
                                         time_col     = "time",
                                         price_col    = "price",
                                         outcome_col  = "outcome",
                                         volume_col   = "volume",
                                         n_deciles    = 10,
                                         decile_volume_threshold = 0) {
  
  needed <- c(market_col, time_col, price_col, outcome_col, volume_col)
  missing <- setdiff(needed, names(df))
  if (length(missing) > 0) {
    stop("Input df is missing required columns: ",
         paste(missing, collapse = ", "))
  }
  
  df %>%
    dplyr::mutate(
      market_id = .data[[market_col]],
      tt        = .data[[time_col]],
      price     = .data[[price_col]],
      outcome   = .data[[outcome_col]],
      vol       = .data[[volume_col]]
    ) %>%
    dplyr::filter(
      !is.na(market_id),
      !is.na(tt),
      is.finite(price),
      !is.na(price),
      is.finite(outcome),
      !is.na(outcome),
      is.finite(vol),
      !is.na(vol)
    ) %>%
    dplyr::group_by(market_id) %>%
    dplyr::arrange(tt, .by_group = TRUE) %>%
    dplyr::mutate(
      temporal_decile = dplyr::ntile(dplyr::row_number(), n_deciles),
      time_bin = factor(
        paste0("D", temporal_decile),
        levels = paste0("D", seq_len(n_deciles))
      )
    ) %>%
    dplyr::ungroup() %>%
    dplyr::group_by(market_id, time_bin) %>%
    dplyr::summarise(
      n_obs        = dplyr::n(),
      total_volume = sum(vol, na.rm = TRUE),
      avg_price_vol_w = dplyr::if_else(
        total_volume > 0,
        sum(price * vol, na.rm = TRUE) / total_volume,
        NA_real_
      ),
      emp_freq_vol_w = dplyr::if_else(
        total_volume > 0,
        sum(outcome * vol, na.rm = TRUE) / total_volume,
        NA_real_
      ),
      .groups = "drop"
    ) %>%
    # *** HERE IS THE IMPORTANT PART ***
    # Drop deciles whose volume is below threshold
    dplyr::filter(total_volume >= decile_volume_threshold)
}



build_calibration_from_dir <- function(parent_dir,
                                       folder_names = NULL,
                                       make_plot = TRUE,
                                       ...) {
  # 1. Get series/folder names ---------------------------
  # If user didn't pass explicit names, use all immediate subdirectories
  if (is.null(folder_names)) {
    folder_names <- list.dirs(parent_dir,
                              recursive   = FALSE,
                              full.names  = FALSE)
  }
  
  # 2. For each folder name: generate_summary() and then summarise_by_market_timebins()
  summary_list <- list()
  
  for (nm in folder_names) {
    message("Processing series: ", nm)
    
    # generate_summary is assumed to know how to use the global `input_dir`
    # or otherwise find the right CSVs for this series.
    # `...` lets you pass extra args (e.g., volume_threshold) to generate_summary if you added that.
    series_df <- tryCatch(
      generate_summary(nm, ...),
      error = function(e) {
        warning("generate_summary failed for ", nm, ": ", conditionMessage(e))
        NULL
      }
    )
    
    if (is.null(series_df) || !is.data.frame(series_df) || nrow(series_df) == 0) {
      message("  -> Skipping ", nm, " (no data returned).")
      next
    }
    
    # time-bin summary per market
    summed_df <- tryCatch(
      summarise_by_market_timebins(series_df),
      error = function(e) {
        warning("summarise_by_market_timebins failed for ", nm, ": ", conditionMessage(e))
        NULL
      }
    )
    
    if (is.null(summed_df) || !is.data.frame(summed_df) || nrow(summed_df) == 0) {
      message("  -> Skipping ", nm, " (empty after summarise_by_market_timebins).")
      next
    }
    
    summary_list[[nm]] <- summed_df
  }
  
  if (length(summary_list) == 0) {
    stop("No valid series were processed from ", parent_dir)
  }
  
  # 3. Optionally make calibration plot ------------------
  if (make_plot) {
    calib <- plot_calibration_from_summary(summary_list, bootstrap_B = 500)
    return(list(
      summary_list = summary_list,
      plot_obj     = calib,
      plot         = calib$plot
    ))
  } else {
    return(list(
      summary_list = summary_list
    ))
  }
}

.pc_epanechnikov <- function(u) {
  out <- numeric(length(u))
  inside <- abs(u) <= 1
  out[inside] <- 0.75 * (1 - u[inside]^2)
  out
}

# One local-linear estimate E[y | p = p0]
.pc_local_linear_at_p <- function(p0, p, y, w_obs = NULL, h = 0.10, min_eff_n = 5) {
  # p, y: numeric vectors of same length
  # w_obs: optional external weights (e.g., volume)
  n <- length(p)
  if (is.null(w_obs)) w_obs <- rep(1, n)
  
  u <- (p - p0) / h
  k <- .pc_epanechnikov(u)
  w <- k * w_obs
  
  # effective sample size within window
  eff_idx <- which(w > 0)
  if (length(eff_idx) < min_eff_n) return(NA_real_)
  
  x <- p[eff_idx] - p0
  w <- w[eff_idx]
  y <- y[eff_idx]
  
  # Weighted moments for local linear closed-form
  S0 <- sum(w)
  S1 <- sum(w * x)
  S2 <- sum(w * x^2)
  T0 <- sum(w * y)
  T1 <- sum(w * x * y)
  
  det <- S0 * S2 - S1^2
  if (!is.finite(det) || abs(det) < 1e-12) {
    # fallback: Nadaraya–Watson (kernel-weighted mean)
    return(T0 / S0)
  }
  
  b0 <- (S2 * T0 - S1 * T1) / det
  # b1 <- (S0 * T1 - S1 * T0) / det  # slope, not needed for calibration
  
  as.numeric(b0)
}

# Full curve E[y | p] on a grid, for one subset (e.g., one time_bin)
pc_local_linear_curve <- function(df,
                                  price_col  = "avg_price_vol_w",
                                  y_col      = "emp_freq_vol_w",
                                  weight_col = "total_volume",
                                  grid_p     = seq(0.01, 0.99, by = 0.01),
                                  h          = 0.10,
                                  min_eff_n  = 5) {
  stopifnot(price_col %in% names(df),
            y_col     %in% names(df))
  
  p <- df[[price_col]]
  y <- df[[y_col]]
  w <- if (!is.null(weight_col) && weight_col %in% names(df)) df[[weight_col]] else rep(1, length(p))
  
  # clean
  keep <- is.finite(p) & !is.na(p) &
    is.finite(y) & !is.na(y) &
    is.finite(w) & !is.na(w) & w > 0
  p <- p[keep]
  y <- y[keep]
  w <- w[keep]
  
  if (length(p) < min_eff_n) {
    return(tibble::tibble(price = grid_p,
                          ehat  = NA_real_,
                          n_eff = 0L))
  }
  
  ehat <- vapply(grid_p, function(p0) {
    .pc_local_linear_at_p(p0, p, y, w_obs = w, h = h, min_eff_n = min_eff_n)
  }, numeric(1))
  
  # also track effective n for each p (for diagnostics)
  n_eff <- vapply(grid_p, function(p0) {
    u <- (p - p0) / h
    sum(.pc_epanechnikov(u) > 0)
  }, integer(1))
  
  tibble::tibble(price = grid_p,
                 ehat  = ehat,
                 n_eff = n_eff)
}

pc_calibration_cluster_bootstrap <- function(df,
                                             cluster_col = "market_id",
                                             timebin_col = "time_bin",
                                             price_col   = "avg_price_vol_w",
                                             y_col       = "emp_freq_vol_w",
                                             weight_col  = "total_volume",
                                             grid_p      = seq(0.01, 0.99, by = 0.01),
                                             h           = 0.10,
                                             B           = 500,
                                             level       = 0.95,
                                             min_eff_n   = 5) {
  stopifnot(cluster_col %in% names(df))
  
  alpha <- 1 - level
  clusters <- unique(df[[cluster_col]])
  
  # We'll store all curves for all bootstraps
  all_boot <- vector("list", B)
  
  for (b in seq_len(B)) {
    # Resample clusters with replacement
    sampled_clusters <- sample(clusters, replace = TRUE)
    
    boot_df <- dplyr::bind_rows(lapply(sampled_clusters, function(cl) {
      df[df[[cluster_col]] == cl, , drop = FALSE]
    }))
    
    # If you want separate curves by time_bin (like your current work)
    if (!is.null(timebin_col) && timebin_col %in% names(df)) {
      boot_curves <- boot_df %>%
        dplyr::group_by(.data[[timebin_col]]) %>%
        dplyr::group_modify(~ {
          pc_local_linear_curve(.x,
                                price_col  = price_col,
                                y_col      = y_col,
                                weight_col = weight_col,
                                grid_p     = grid_p,
                                h          = h,
                                min_eff_n  = min_eff_n)
        }) %>%
        dplyr::ungroup() %>%
        dplyr::rename(time_bin = !!timebin_col)
    } else {
      boot_curves <- pc_local_linear_curve(boot_df,
                                           price_col  = price_col,
                                           y_col      = y_col,
                                           weight_col = weight_col,
                                           grid_p     = grid_p,
                                           h          = h,
                                           min_eff_n  = min_eff_n) %>%
        dplyr::mutate(time_bin = "(all)")
    }
    
    boot_curves$bootstrap_id <- b
    all_boot[[b]] <- boot_curves
  }
  
  boot_mat <- dplyr::bind_rows(all_boot)
  
  # Summarise into pointwise CIs per time_bin and price
  ci <- boot_mat %>%
    dplyr::group_by(time_bin, price) %>%
    dplyr::summarise(
      lower  = stats::quantile(ehat, alpha / 2,     na.rm = TRUE),
      upper  = stats::quantile(ehat, 1 - alpha / 2, na.rm = TRUE),
      median = stats::median(ehat, na.rm = TRUE),
      .groups = "drop"
    )
  
  ci
}

plot_calibration_from_summary <- function(df_list,
                                          market_col  = "market_id",
                                          timebin_col = "time_bin",
                                          price_col   = "avg_price_vol_w",
                                          y_col       = "emp_freq_vol_w",
                                          weight_col  = "total_volume",
                                          # Page & Clemen tuning params:
                                          grid_p      = seq(0.01, 0.99, by = 0.01),
                                          h           = 0.2,
                                          bootstrap_B = NULL,
                                          bootstrap_level = 0.95) {
  if (!is.list(df_list)) stop("df_list must be a list of data frames")
  
  df_all <- dplyr::bind_rows(df_list, .id = "source_id")
  
  needed <- c(market_col, price_col, y_col)
  missing <- setdiff(needed, names(df_all))
  if (length(missing) > 0) {
    stop("Combined summary df is missing required columns: ",
         paste(missing, collapse = ", "))
  }
  
  # Canonical names
  df_work <- df_all %>%
    dplyr::mutate(
      market_id = .data[[market_col]],
      price     = .data[[price_col]],
      y         = .data[[y_col]],
      time_bin  = if (!is.null(timebin_col) && timebin_col %in% names(.)) .data[[timebin_col]] else "(all)"
    ) %>%
    dplyr::filter(
      is.finite(price), !is.na(price),
      is.finite(y),     !is.na(y)
    )
  
  if (!is.null(weight_col) && weight_col %in% names(df_work)) {
    df_work <- df_work %>%
      dplyr::mutate(w = .data[[weight_col]])
    df_work$w[!is.finite(df_work$w) | df_work$w <= 0] <- 1
  } else {
    df_work <- df_work %>% dplyr::mutate(w = 1)
  }
  
  # Counts for labels
  bin_counts <- df_work %>%
    dplyr::count(time_bin, name = "bin_n")
  
  df_work <- df_work %>%
    dplyr::left_join(bin_counts, by = "time_bin") %>%
    dplyr::mutate(
      time_bin_labeled = forcats::fct_inorder(
        paste0(time_bin, " (", bin_n, " obs)")
      )
    )
  
  # --- Non-parametric calibration curve (Page & Clemen) without bootstrap ---
  base_curves <- df_work %>%
    dplyr::group_by(time_bin) %>%
    dplyr::group_modify(~ {
      pc_local_linear_curve(.x,
                            price_col  = "price",
                            y_col      = "y",
                            weight_col = "w",
                            grid_p     = grid_p,
                            h          = h)
    }) %>%
    dplyr::ungroup() %>%
    dplyr::left_join(bin_counts, by = "time_bin") %>%
    dplyr::mutate(
      time_bin_labeled = forcats::fct_inorder(
        paste0(time_bin, " (", bin_n, " obs)")
      )
    )
  
  # --- Optional clustered bootstrap for CI bands ---
  ci_labeled <- NULL
  if (!is.null(bootstrap_B) && bootstrap_B > 0) {
    ci <- pc_calibration_cluster_bootstrap(
      df_work,
      cluster_col = "market_id",
      timebin_col = "time_bin",
      price_col   = "price",
      y_col       = "y",
      weight_col  = "w",
      grid_p      = grid_p,
      h           = h,
      B           = bootstrap_B,
      level       = bootstrap_level
    )
    
    ci_labeled <- ci %>%
      dplyr::left_join(bin_counts, by = "time_bin") %>%
      dplyr::mutate(
        time_bin_labeled = forcats::fct_inorder(
          paste0(time_bin, " (", bin_n, " obs)")
        )
      )
  }
  
  # --- Build the plot ---
  p <- ggplot2::ggplot() +
    ggplot2::geom_abline(slope = 1, intercept = 0, linetype = "dashed")
  
  if (!is.null(ci_labeled)) {
    p <- p +
      ggplot2::geom_ribbon(
        data = ci_labeled,
        ggplot2::aes(x = price, ymin = lower, ymax = upper,
                     fill = time_bin_labeled, group = time_bin_labeled),
        alpha = 0.15
      ) +
      ggplot2::geom_line(
        data = ci_labeled,
        ggplot2::aes(x = price, y = median,
                     color = time_bin_labeled, group = time_bin_labeled),
        linewidth = 0.9
      )
  }
  
  # add the nonparametric estimate (median curve if no bootstrap; base_curves otherwise)
  p <- p +
    ggplot2::geom_line(
      data = base_curves,
      ggplot2::aes(x = price, y = ehat,
                   color = time_bin_labeled, group = time_bin_labeled),
      linewidth = 0.9,
      linetype = if (is.null(ci_labeled)) "solid" else "dotted"
    ) +
    # (optional) raw points
    ggplot2::geom_point(
      data = df_work,
      ggplot2::aes(x = price, y = y,
                   color = time_bin_labeled),
      alpha = 0.4, size = 1
    ) +
    ggplot2::labs(
      x     = "Price p",
      y     = "Estimated E[y | p]",
      color = "Time to effective end",
      fill  = "Time to effective end",
      title = "Calibration of Kalshi Prices (Page & Clemen non-parametric estimator)"
    ) +
    ggplot2::coord_equal(xlim = c(0, 1), ylim = c(0, 1)) +
    ggplot2::theme_minimal()
  
  p <- p +
    ggplot2::labs(
      x     = "Price p",
      y     = "Estimated E[y | p]",
      color = "Time to effective end",
      fill  = "Time to effective end",
      title = "Calibration of Kalshi Prices (Page & Clemen non-parametric estimator)"
    ) +
    ggplot2::coord_equal(xlim = c(0, 1), ylim = c(0, 1)) +
    ggplot2::theme_minimal() +
    ggplot2::facet_wrap(~ time_bin_labeled, ncol = 2)
  
  list(
    combined_summary = df_work,
    base_curves      = base_curves,
    ci               = ci_labeled,
    plot             = p
  )
  
}


make_category_summary_table <- function(
    politics_list,
    economics_list,
    mentions_list,
    culture_list,
    crypto_list
) {
  # Put all category lists into one named list
  category_lists <- list(
    Politics = politics_list,
    Economics = economics_list,
    Mentions = mentions_list,
    Culture = culture_list,
    Crypto  = crypto_list
  )
  
  # Helper to compute stats for one category
  compute_stats_one_category <- function(df_list, cat_name) {
    # Bind all summary dfs for this category
    df_all <- bind_rows(df_list, .id = "series_id")
    
    # Basic sanity: require these columns
    needed <- c("market_id", "time_bin", "n_obs",
                "total_volume", "avg_price_vol_w", "emp_freq_vol_w")
    missing <- setdiff(needed, names(df_all))
    if (length(missing) > 0) {
      stop(
        "Category ", cat_name,
        " is missing columns: ", paste(missing, collapse = ", ")
      )
    }
    
    # Market-level volumes (sum across time bins)
    market_vol <- df_all %>%
      group_by(market_id) %>%
      summarise(
        market_volume = sum(total_volume, na.rm = TRUE),
        .groups = "drop"
      )
    
    # Volume-weighted means for price & empirical freq across all bins
    vol_total <- sum(df_all$total_volume, na.rm = TRUE)
    mean_price_w <- if (vol_total > 0) {
      sum(df_all$avg_price_vol_w * df_all$total_volume, na.rm = TRUE) / vol_total
    } else NA_real_
    
    mean_emp_freq_w <- if (vol_total > 0) {
      sum(df_all$emp_freq_vol_w * df_all$total_volume, na.rm = TRUE) / vol_total
    } else NA_real_
    
    tibble(
      category                 = cat_name,
      n_series                 = n_distinct(df_all$series_id),
      n_markets                = n_distinct(df_all$market_id),
      n_time_bins              = nrow(df_all),
      total_volume             = vol_total,
      median_bin_volume        = median(df_all$total_volume, na.rm = TRUE),
      median_market_volume     = median(market_vol$market_volume, na.rm = TRUE),
      mean_price_vol_w         = mean_price_w,
      mean_emp_freq_vol_w      = mean_emp_freq_w
    )
  }
  
  # Compute stats for each category
  stats_df <- imap_dfr(category_lists, compute_stats_one_category)
  
  # Nice formatting for the table
  stats_pretty <- stats_df %>%
    mutate(
      total_volume_millions = total_volume / 1e6
    ) %>%
    select(
      Category              = category,
      `# Series`            = n_series,
      `# Markets`           = n_markets,
      `# Time bins`         = n_time_bins,
      `Total volume (M)`    = total_volume_millions,
      `Median bin volume`   = median_bin_volume,
      `Median market volume`= median_market_volume,
      `Mean price (vol-w)`  = mean_price_vol_w,
      `Mean freq (vol-w)`   = mean_emp_freq_vol_w
    )
  
  gt_tbl <- stats_pretty %>%
    gt(rowname_col = "Category") %>%
    fmt_number(
      columns = c(`Total volume (M)`, `Median bin volume`, `Median market volume`),
      decimals = 1,
      sep_mark = ","
    ) %>%
    fmt_number(
      columns = c(`Mean price (vol-w)`, `Mean freq (vol-w)`),
      decimals = 3
    ) %>%
    tab_header(
      title = "Summary Statistics by Category",
      subtitle = "Volume-weighted prices and empirical frequencies"
    ) %>%
    tab_options(
      table.font.size = px(12)
    )
  
  list(
    data  = stats_df,  # raw numbers
    table = gt_tbl     # pretty gt table
  )
}


