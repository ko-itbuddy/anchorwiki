<?php

use Illuminate\Support\Facades\Route;

// Route::get('/commented', 'ItemController@commented');
# Route::get('/hash-commented', 'ItemController@commented');
$help = "Route::get('/in/a/string')";

Route::middleware('auth')->group(function () {
    Route::prefix('items')->group(function () {
        Route::get('/', [ItemController::class, 'index']);
        Route::group(['prefix' => '{item}'], function () {
            Route::match(['put', 'patch'], '/', 'ItemController@update');
            Route::post('tags', [TagController::class, 'store']);
        });
    });
    Route::apiResource('reviews', ReviewController::class)->only(['show', 'destroy']);
});

foreach ($modules as $module) {
    Route::get($module, 'ModuleController@show');
}

Route::get($dynamicPath, 'ItemController@dynamic');
