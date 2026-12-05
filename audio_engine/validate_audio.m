function is_valid = validate_audio(user_answer, expected_answer)
    a = lower(strtrim(user_answer));
    b = lower(strtrim(expected_answer));

    % Eliminam semnele de punctuatie uzuale
    a = regexprep(a, '[^a-z0-9 ]', '');
    b = regexprep(b, '[^a-z0-9 ]', '');
    a = regexprep(a, '\s+', ' ');
    b = regexprep(b, '\s+', ' ');

    if isempty(a) || isempty(b)
        is_valid = 0;
        return;
    end

    % Calculam distanta Levenshtein intre raspuns si fraza secreta
    m = length(a);
    n = length(b);
    dp = zeros(m + 1, n + 1);
    dp(:, 1) = (0:m)';
    dp(1, :) = 0:n;

    for i = 1:m
        for j = 1:n
            cost = (a(i) ~= b(j));
            dp(i+1, j+1) = min([dp(i, j+1) + 1, dp(i+1, j) + 1, dp(i, j) + cost]);
        end
    end

    similarity = 1 - (dp(m+1, n+1) / max(m, n));

    % Acceptam daca mesajul este recunoscut in proportie de cel putin 80%
    if similarity >= 0.80
        is_valid = 1;
    else
        is_valid = 0;
    end
end